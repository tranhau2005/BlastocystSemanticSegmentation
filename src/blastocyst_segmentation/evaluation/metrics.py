from __future__ import annotations

import numpy as np
from scipy.ndimage import binary_erosion, distance_transform_edt


def _check(prediction: np.ndarray, target: np.ndarray):
    prediction, target = np.asarray(prediction, bool), np.asarray(target, bool)
    if prediction.shape != target.shape:
        raise ValueError(f"Shape mismatch: {prediction.shape} != {target.shape}")
    return prediction, target


def dice_score(prediction: np.ndarray, target: np.ndarray) -> float:
    prediction, target = _check(prediction, target)
    denominator = prediction.sum() + target.sum()
    return 1.0 if denominator == 0 else float(2 * np.logical_and(prediction, target).sum() / denominator)


def iou_score(prediction: np.ndarray, target: np.ndarray) -> float:
    prediction, target = _check(prediction, target)
    union = np.logical_or(prediction, target).sum()
    return 1.0 if union == 0 else float(np.logical_and(prediction, target).sum() / union)


def hd95(prediction: np.ndarray, target: np.ndarray, spacing=None) -> float:
    prediction, target = _check(prediction, target)
    if not prediction.any() or not target.any():
        return float("nan")
    spacing = spacing or (1.0,) * prediction.ndim
    pred_surface = prediction ^ binary_erosion(prediction)
    target_surface = target ^ binary_erosion(target)
    target_distance = distance_transform_edt(~target_surface, sampling=spacing)
    pred_distance = distance_transform_edt(~pred_surface, sampling=spacing)
    distances = np.concatenate((target_distance[pred_surface], pred_distance[target_surface]))
    return float(np.percentile(distances, 95))


def region_metrics(prediction: np.ndarray, target: np.ndarray, names=("WT", "TC", "ET")) -> dict[str, float]:
    if prediction.shape[0] != len(names):
        raise ValueError("Expected channels-first region arrays")
    result = {}
    for index, name in enumerate(names):
        result[f"dice_{name}"] = dice_score(prediction[index], target[index])
        result[f"iou_{name}"] = iou_score(prediction[index], target[index])
        result[f"hd95_{name}"] = hd95(prediction[index], target[index])
    result["macro_dice"] = float(np.mean([result[f"dice_{name}"] for name in names]))
    result["macro_iou"] = float(np.mean([result[f"iou_{name}"] for name in names]))
    return result


def paired_bootstrap_interval(
    first: np.ndarray, second: np.ndarray, samples: int = 10_000, seed: int = 42
) -> tuple[float, float, float]:
    first, second = np.asarray(first, float), np.asarray(second, float)
    if first.shape != second.shape or first.ndim != 1:
        raise ValueError("Paired inputs must be one-dimensional and have equal shape")
    differences = first - second
    rng = np.random.default_rng(seed)
    indices = rng.integers(0, len(differences), size=(samples, len(differences)))
    estimates = differences[indices].mean(axis=1)
    return float(differences.mean()), *np.percentile(estimates, [2.5, 97.5]).tolist()
