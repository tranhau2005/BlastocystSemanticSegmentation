"""Calibrate the review threshold on training-partition out-of-fold predictions."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import torch
from PIL import Image

from common import ROOT
from blastocyst_segmentation import CLASSES
from blastocyst_segmentation.data.blastocyst import discover_blastocyst
from blastocyst_segmentation.data.manifests import manifest_hash, read_rows
from blastocyst_segmentation.evaluation.metrics import dice_score
from blastocyst_segmentation.models.factory import build_model
from blastocyst_segmentation.serving.predictor import Predictor

DEFAULT_EXPERIMENT = ROOT / 'artifacts/experiments/blastocyst_train_only_2x3090'


def fold_records(data_config: str | Path, manifest: str | Path) -> dict[int, list[dict]]:
    """Select only train-split records named by the fold manifest."""
    records = {r['image_id']: r for r in discover_blastocyst(data_config, splits=('train',))}
    rows = read_rows(manifest)
    ids = [row['image_id'] for row in rows]
    if len(set(ids)) != len(ids):
        raise ValueError('Manifest contains duplicate image IDs')
    missing = set(ids) - records.keys()
    if missing:
        raise ValueError(f'Manifest contains IDs outside the training partition: {sorted(missing)[:3]}')
    folds = {i: [] for i in range(5)}
    for row in rows:
        fold = int(row['fold'])
        if fold not in folds:
            raise ValueError(f'Unexpected fold: {fold}')
        folds[fold].append(records[row['image_id']])
    return folds


def fit_tau(rows: list[dict]) -> float:
    """Maximize recall of the worst 10–15% Dice within a 10–15% review budget.

    If ties or mandatory empty-mask reviews make that rate impossible, choose
    the closest achievable rate and retain the actual rate in the output.
    """
    if not rows:
        raise ValueError('Cannot calibrate an empty set')
    n = len(rows)
    worst_count = max(1, round(n * 0.125))
    worst = set(sorted(range(n), key=lambda i: rows[i]['dice'])[:worst_count])
    candidates = sorted({0.0, 1.0, *(float(np.nextafter(row['confidence'], 1.0)) for row in rows if row['confidence'] < 1.0)})
    def score(tau):
        selected = {i for i, row in enumerate(rows) if row['empty'] or row['confidence'] < tau}
        rate = len(selected) / n
        distance = max(0.1 - rate, 0, rate - 0.15)
        return (-distance, len(selected & worst), -abs(rate - 0.125), -tau)
    return max(candidates, key=score)


def calibrate(data_config: Path, manifest: Path, experiment: Path, output: Path,
              image_size: int = 384) -> dict:
    from matplotlib import pyplot as plt

    folds = fold_records(data_config, manifest)
    if any(not records for records in folds.values()):
        raise ValueError('Each of the five manifest folds must contain at least one image')
    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    digest = manifest_hash(manifest)
    rows = []
    for fold, records in folds.items():
        checkpoint_path = experiment / 'segformer_b2' / f'fold_{fold}' / 'best.pt'
        checkpoint = torch.load(checkpoint_path, map_location='cpu', weights_only=False)
        meta = checkpoint['metadata']
        if (meta.get('model') != 'segformer_b2' or tuple(meta.get('classes', ())) != CLASSES
                or meta.get('fold') != fold or meta.get('manifest_hash') != digest):
            raise ValueError(f'Checkpoint does not match fold or manifest: {checkpoint_path}')
        model = build_model('segformer_b2', 3, 3, pretrained=False)
        model.load_state_dict(checkpoint['model_state'], strict=True)
        predictor = Predictor(model, meta['normalization_mean'], meta['normalization_std'],
                              image_size=image_size, device=device)
        for record in records:
            prediction = predictor.predict(Path(record['image_path']).read_bytes())
            targets = []
            for path in record['mask_paths']:
                with Image.open(path) as mask:
                    targets.append(np.asarray(mask.convert('L')) > 0)
            dice = float(np.mean([dice_score(prediction.masks[i], targets[i]) for i in range(3)]))
            rows.append({'image_id': record['image_id'], 'fold': fold, 'dice': dice,
                         'confidence': prediction.confidence['confidence'],
                         'empty': bool(prediction.confidence['empty_classes'])})
        del predictor, model
    tau = fit_tau(rows)
    for row in rows:
        row['needs_review'] = bool(row['empty'] or row['confidence'] < tau)
    result = {'tau': tau, 'flagged_fraction': sum(row['needs_review'] for row in rows) / len(rows),
              'images': rows}
    output.mkdir(parents=True, exist_ok=True)
    (output / 'calibration.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    fig, ax = plt.subplots()
    ax.scatter([row['confidence'] for row in rows], [row['dice'] for row in rows], s=12)
    ax.axvline(tau, color='red', linestyle='--', label=f'tau = {tau:.3f}')
    ax.set(xlabel='Confidence', ylabel='Macro Dice', title='Out-of-fold confidence and Dice')
    ax.legend()
    fig.tight_layout()
    fig.savefig(output / 'calibration.png', dpi=150)
    plt.close(fig)
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-config', type=Path, default=ROOT / 'configs/blastocyst_data.yaml')
    parser.add_argument('--manifest', type=Path, default=ROOT / 'manifests/blastocyst_folds.csv')
    parser.add_argument('--experiment', type=Path, default=DEFAULT_EXPERIMENT)
    parser.add_argument('--output', type=Path, default=ROOT / 'artifacts/aws_lab')
    parser.add_argument('--image-size', type=int, default=384)
    args = parser.parse_args(argv)
    result = calibrate(args.data_config, args.manifest, args.experiment, args.output, args.image_size)
    print(f"tau={result['tau']:.6f}; flagged={result['flagged_fraction']:.1%}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
