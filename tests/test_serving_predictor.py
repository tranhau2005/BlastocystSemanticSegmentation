import base64
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import torch
from PIL import Image

from blastocyst_segmentation.data.transforms import pad_resize
from blastocyst_segmentation.evaluation.metrics import dice_score
from blastocyst_segmentation.serving.predictor import (
    Predictor, compute_confidence, compute_metrics, undo_pad_resize,
)
from blastocyst_segmentation.serving.sagemaker_handler import input_fn, output_fn, predict_fn


def test_undo_pad_resize_rectangular_mask():
    mask = np.zeros((40, 80), dtype=np.uint8)
    mask[10:30, 20:60] = 1
    resized = pad_resize(mask, 128, nearest=True)
    restored = undo_pad_resize(resized, mask.shape, nearest=True)
    assert np.array_equal(restored, mask)


def test_metrics_disks_and_annuli():
    y, x = np.ogrid[-80:81, -80:81]
    radius = np.sqrt(x*x + y*y)
    masks = np.stack((radius <= 15, (radius <= 50) & (radius >= 40),
                      (radius <= 65) & (radius >= 60)))
    metrics = compute_metrics(masks)
    assert metrics['area_px']['ICM'] == int(masks[0].sum())
    assert metrics['area_px']['ZP'] == int(masks[2].sum())
    assert metrics['icm_fraction'] == pytest.approx(masks[0].sum() / (masks[0].sum() + masks[1].sum()))
    assert metrics['mean_thickness_px']['TE'] == pytest.approx(10, abs=1.5)
    assert metrics['mean_thickness_px']['ZP'] == pytest.approx(5, abs=1.5)
    assert metrics['equivalent_diameter_px'] == pytest.approx(130, abs=2)


def test_confidence_certain_ambiguous_and_empty():
    probs = np.zeros((3, 8, 8), dtype=np.float32)
    probs[:, 2:6, 2:6] = 1
    assert compute_confidence(probs, tau=0.5)['confidence'] == 1
    assert not compute_confidence(probs, tau=0.5)['needs_review']
    assert compute_confidence(np.full_like(probs, 0.5), tau=0.5)['needs_review']
    probs[0] = 0
    assert compute_confidence(probs, tau=0.5)['needs_review']
    assert compute_confidence(probs, tau=0.5)['empty_classes'] == ['ICM']
    probs[0, 0, 0] = 1
    probs[0, 0, 1] = 0.4
    assert 0 <= compute_confidence(probs, tau=0.5)['confidence'] <= 1


class FixedModel(torch.nn.Module):
    def forward(self, images):
        return torch.stack((torch.ones_like(images[:, 0]), -torch.ones_like(images[:, 0]),
                            torch.ones_like(images[:, 0])), dim=1)


def test_handler_round_trip():
    image = Image.new('RGB', (80, 40), 'white')
    buffer = io.BytesIO()
    image.save(buffer, format='PNG')
    predictor = Predictor(FixedModel(), [0.5]*3, [0.25]*3, image_size=64, tau=0.5)
    request = input_fn(buffer.getvalue(), 'image/png')
    response = json.loads(output_fn(predict_fn(request, predictor), 'application/json'))
    assert set(response) == {'masks', 'overlay', 'metrics', 'confidence'}
    assert set(response['masks']) == {'ICM', 'TE', 'ZP'}
    assert response['confidence']['needs_review']
    for encoded in [*response['masks'].values(), response['overlay']]:
        with Image.open(io.BytesIO(base64.b64decode(encoded))) as decoded:
            assert decoded.size == image.size
    with pytest.raises(ValueError):
        input_fn(b'', 'application/json')
    with pytest.raises(ValueError):
        output_fn(None, 'text/plain')


@pytest.mark.slow
def test_predictor_matches_evaluation_on_three_generated_images(tmp_path):
    from blastocyst_segmentation.data.blastocyst import BlastocystDataset
    from blastocyst_segmentation.models.factory import build_model
    from blastocyst_segmentation.serving.predictor import load_predictor
    from transformers import SegformerConfig

    checkpoint_path = Path(os.environ.get('BLASTOCYST_CHECKPOINT',
                           'artifacts/experiments/blastocyst_train_only_2x3090/final/final.pt'))
    if not checkpoint_path.is_file():
        pytest.skip('Final checkpoint is not available in this worktree')
    checkpoint = torch.load(checkpoint_path, map_location='cpu', weights_only=False)
    config = SegformerConfig.from_pretrained('nvidia/mit-b2', local_files_only=True)
    config.save_pretrained(tmp_path / 'config')
    torch.save(checkpoint, tmp_path / 'final.pt')
    predictor = load_predictor(tmp_path)
    model = build_model('segformer_b2', 3, 3, pretrained=False)
    model.load_state_dict(checkpoint['model_state'])
    model.eval()
    rng = np.random.default_rng(7)
    for index in range(3):
        array = rng.integers(0, 256, (384, 384, 3), dtype=np.uint8)
        path = tmp_path / f'image-{index}.png'
        Image.fromarray(array).save(path)
        masks = []
        for c in range(3):
            mask_path = tmp_path / f'mask-{c}.png'
            Image.fromarray(np.zeros((384, 384), dtype=np.uint8)).save(mask_path)
            masks.append(str(mask_path))
        ds = BlastocystDataset([{'image_path': str(path), 'mask_paths': masks, 'image_id': str(index)}],
                               384, mean=predictor.mean, std=predictor.std)
        with torch.inference_mode():
            expected = (torch.sigmoid(model(ds[0]['image'].unsqueeze(0)))[0] >= 0.5).numpy()
        actual = predictor.predict(path.read_bytes()).masks
        assert all(dice_score(actual[i], expected[i]) >= 0.999 for i in range(3))


def test_archive_loads_offline_with_small_segformer(tmp_path, monkeypatch):
    import importlib.util
    import sys
    from transformers import SegformerConfig, SegformerForSemanticSegmentation
    from blastocyst_segmentation.models.factory import SegFormerWrapper
    from blastocyst_segmentation.serving.sagemaker_handler import model_fn

    sys.path.insert(0, str(Path('scripts/aws').resolve()))
    try:
        spec = importlib.util.spec_from_file_location('package_model', 'scripts/aws/package_model.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        config = SegformerConfig(num_labels=3, depths=[1, 1, 1, 1], hidden_sizes=[8, 16, 20, 32],
                                 num_attention_heads=[1, 2, 5, 8], decoder_hidden_size=16)
        model = SegFormerWrapper(SegformerForSemanticSegmentation(config)).value
        checkpoint = tmp_path / 'checkpoint.pt'
        torch.save({'model_state': model.state_dict(), 'metadata': {'model': 'segformer_b2',
                    'classes': ['ICM', 'TE', 'ZP'], 'normalization_mean': [0.5]*3,
                    'normalization_std': [0.25]*3}}, checkpoint)
        monkeypatch.setattr(SegformerConfig, 'from_pretrained', lambda *args, **kwargs: config)
        archive = tmp_path / 'model.tar.gz'
        module.build_archive(checkpoint, archive, tau=0.6, image_size=32)
        import tarfile
        with tarfile.open(archive) as tar:
            names = tar.getnames()
            assert 'code/inference.py' in names
            assert 'code/blastocyst_segmentation/serving/predictor.py' in names
            tar.extractall(tmp_path / 'unpacked', filter='data')
        monkeypatch.undo()
        monkeypatch.setenv('HF_HUB_OFFLINE', '1')
        loaded = model_fn(tmp_path / 'unpacked')
        assert loaded.tau == 0.6
        image = io.BytesIO()
        Image.new('RGB', (32, 32)).save(image, format='PNG')
        assert loaded.predict(image.getvalue()).masks.shape == (3, 32, 32)
        image_path = tmp_path / 'input.png'
        image_path.write_bytes(image.getvalue())
        unpacked = tmp_path / 'unpacked'
        env = {**os.environ, 'HF_HUB_OFFLINE': '1', 'PYTHONPATH': str(unpacked / 'code'),
               'OMP_NUM_THREADS': '1'}
        command = '''
from pathlib import Path
import blastocyst_segmentation
from blastocyst_segmentation.serving.sagemaker_handler import model_fn, predict_fn
assert Path(blastocyst_segmentation.__file__).is_relative_to(Path.cwd() / "code")
assert predict_fn(Path("../input.png").read_bytes(), model_fn(".")).masks.shape == (3, 32, 32)
'''
        subprocess.run([sys.executable, '-c', command], cwd=unpacked, env=env, check=True, timeout=60)
    finally:
        sys.path.pop(0)


def test_oof_selection_and_tau_do_not_use_held_out(tmp_path, monkeypatch):
    import importlib.util
    import sys
    sys.path.insert(0, str(Path('scripts/aws').resolve()))
    try:
        spec = importlib.util.spec_from_file_location('calibrate_confidence', 'scripts/aws/calibrate_confidence.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        manifest = tmp_path / 'folds.csv'
        manifest.write_text('image_id,fold\na,0\nb,1\n')
        def discover(path, splits):
            assert splits == ('train',)
            return [{'image_id': 'a'}, {'image_id': 'b'}]
        monkeypatch.setattr(module, 'discover_blastocyst', discover)
        assert [x['image_id'] for x in module.fold_records('unused', manifest)[0]] == ['a']
        rows = [{'dice': i / 10, 'confidence': i / 10, 'empty': False} for i in range(10)]
        tau = module.fit_tau(rows)
        assert sum(row['confidence'] < tau for row in rows) == 1
        manifest.write_text('image_id,fold\na,0\na,1\n')
        with pytest.raises(ValueError, match='duplicate'):
            module.fold_records('unused', manifest)
    finally:
        sys.path.pop(0)


def test_upload_uses_sts_owner_and_configured_prefix(tmp_path):
    import importlib.util
    import sys
    import boto3
    from botocore.stub import ANY, Stubber

    sys.path.insert(0, str(Path('scripts/aws').resolve()))
    try:
        spec = importlib.util.spec_from_file_location('package_model_upload', 'scripts/aws/package_model.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        session = boto3.Session(aws_access_key_id='testing', aws_secret_access_key='testing', region_name='us-east-1')
        sts = session.client('sts')
        s3 = session.client('s3')
        sts_stub, s3_stub = Stubber(sts), Stubber(s3)
        sts_stub.add_response('get_caller_identity', {'Account': '123456789012', 'UserId': 'test',
                              'Arn': 'arn:aws:iam::123456789012:user/test'}, {})
        s3_stub.add_response('put_object', {}, {'Bucket': 'example-bucket', 'Key': 'models/model.tar.gz',
                             'Body': ANY, 'ExpectedBucketOwner': '123456789012'})
        class StubSession:
            def client(self, service, region_name):
                return {'sts': sts, 's3': s3}[service]
        config = {'region': 'us-east-1', 'bucket': 'example-bucket', 'prefixes': {'models': 'models/'}}
        archive = tmp_path / 'model.tar.gz'
        archive.write_bytes(b'archive')
        with sts_stub, s3_stub:
            assert module.upload_archive(archive, config, StubSession()) == 's3://example-bucket/models/model.tar.gz'
            sts_stub.assert_no_pending_responses()
            s3_stub.assert_no_pending_responses()
    finally:
        sys.path.pop(0)
