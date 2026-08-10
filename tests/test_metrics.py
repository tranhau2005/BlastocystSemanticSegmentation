import numpy as np

from blastocyst_segmentation.evaluation import dice_score, hd95, iou_score, region_metrics


def test_empty_mask_policy():
    empty = np.zeros((4, 4), dtype=bool)
    nonempty = empty.copy(); nonempty[0, 0] = True
    assert dice_score(empty, empty) == 1
    assert dice_score(empty, nonempty) == 0
    assert np.isnan(hd95(empty, nonempty))


def test_known_overlap_metrics():
    target = np.array([1, 1, 0, 0], dtype=bool)
    prediction = np.array([1, 0, 1, 0], dtype=bool)
    assert dice_score(prediction, target) == 0.5
    assert iou_score(prediction, target) == 1 / 3


def test_region_macro_dice():
    target = np.zeros((3, 2, 2), dtype=bool)
    prediction = target.copy()
    assert region_metrics(prediction, target)["macro_dice"] == 1
