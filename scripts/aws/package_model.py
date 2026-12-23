"""Build an offline SageMaker model archive; upload only with --yes."""
from __future__ import annotations

import argparse
import json
import shutil
import tarfile
import tempfile
from pathlib import Path

from common import ROOT, load_lab_config, make_client

DEFAULT_CHECKPOINT = ROOT / 'artifacts/experiments/blastocyst_train_only_2x3090/final/final.pt'
DEFAULT_OUTPUT = ROOT / 'artifacts/aws_lab/model.tar.gz'


def build_archive(checkpoint: str | Path, output: str | Path, tau: float = 0.5,
                  image_size: int = 384) -> Path:
    from transformers import SegformerConfig

    checkpoint, output = Path(checkpoint), Path(output)
    if not checkpoint.is_file():
        raise FileNotFoundError(checkpoint)
    if not 0 <= tau <= 1 or image_size <= 0:
        raise ValueError('Invalid confidence threshold or image size')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        shutil.copy2(checkpoint, root / 'final.pt')
        config = SegformerConfig.from_pretrained('nvidia/mit-b2', local_files_only=True)
        config.save_pretrained(root / 'config')
        (root / 'serving.json').write_text(json.dumps({'tau': tau, 'image_size': image_size}), encoding='utf-8')
        code = root / 'code'
        code.mkdir()
        (code / 'inference.py').write_text(
            'from blastocyst_segmentation.serving.sagemaker_handler import model_fn, input_fn, predict_fn, output_fn\n',
            encoding='utf-8',
        )
        (code / 'requirements.txt').write_text(
            'transformers==4.57.6\nnumpy>=1.26,<3\nPillow>=10,<12\nscipy>=1.11,<2\nscikit-learn>=1.4,<2\n', encoding='utf-8')
        shutil.copytree(ROOT / 'src/blastocyst_segmentation', code / 'blastocyst_segmentation',
                        ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        with tarfile.open(output, 'w:gz') as archive:
            for item in sorted(root.iterdir()):
                archive.add(item, arcname=item.name)
        with tarfile.open(output, 'r:gz') as archive:
            for member in archive.getmembers():
                if member.isfile():
                    print(f'{member.name}: {member.size} bytes')
        print(f'{output}: {output.stat().st_size} bytes compressed')
    return output


def upload_archive(path: str | Path, config: dict, session=None) -> str:
    account = make_client('sts', config, session).get_caller_identity()['Account']
    key = f"{config['prefixes']['models'].strip('/')}/{Path(path).name}"
    with Path(path).open('rb') as body:
        make_client('s3', config, session).put_object(
            Bucket=config['bucket'], Key=key, Body=body, ExpectedBucketOwner=account)
    return f"s3://{config['bucket']}/{key}"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', default=str(ROOT / 'configs/aws_lab.yaml'))
    parser.add_argument('--checkpoint', type=Path, default=DEFAULT_CHECKPOINT)
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument('--image-size', type=int, default=384)
    parser.add_argument('--yes', action='store_true', help='Upload the archive to the configured bucket')
    args = parser.parse_args(argv)
    config = load_lab_config(args.config)
    output = build_archive(args.checkpoint, args.output, float(config['a2i']['tau']), args.image_size)
    if args.yes:
        print(f'Uploaded {upload_archive(output, config)}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
