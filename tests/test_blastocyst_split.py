from pathlib import Path

import numpy as np
import pytest
import yaml
from PIL import Image

from blastocyst_segmentation.data.blastocyst import discover_blastocyst, records_for_fold
from blastocyst_segmentation.data.manifests import write_rows


def _write_example(root: Path, split: str, image_id: str) -> None:
    image_dir = root / "semantic" / "images" / split
    image_dir.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.zeros((8, 8, 3), dtype=np.uint8)).save(image_dir / f"{image_id}.bmp")
    for class_name in ("ICM", "TE", "ZP"):
        mask_dir = root / "semantic" / "masks" / split / class_name
        mask_dir.mkdir(parents=True, exist_ok=True)
        Image.fromarray(np.zeros((8, 8), dtype=np.uint8)).save(
            mask_dir / f"{image_id} {class_name}_Mask.bmp"
        )


def _data_config(tmp_path: Path) -> Path:
    root = tmp_path / "data"
    _write_example(root, "train", "train_image")
    _write_example(root, "val", "held_out_image")
    config = {
        "root": str(root),
        "semantic": {
            "train_images": "semantic/images/train",
            "val_images": "semantic/images/val",
            "train_masks": "semantic/masks/train",
            "val_masks": "semantic/masks/val",
            "mask_filename": "{image_id} {class_name}_Mask.bmp",
        },
        "classes": [{"name": name} for name in ("ICM", "TE", "ZP")],
    }
    path = tmp_path / "data.yaml"
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    return path


def test_split_discovery_keeps_held_out_images_separate(tmp_path):
    config = _data_config(tmp_path)
    assert [row["image_id"] for row in discover_blastocyst(config, ("train",))] == ["train_image"]
    assert [row["image_id"] for row in discover_blastocyst(config, ("val",))] == ["held_out_image"]


def test_fold_reader_rejects_held_out_test_ids(tmp_path):
    config = _data_config(tmp_path)
    manifest = write_rows(
        tmp_path / "folds.csv",
        [{"image_id": "held_out_image", "specimen_group": "held_out_image", "fold": 0}],
    )
    with pytest.raises(ValueError, match="outside the training split"):
        records_for_fold(str(config), str(manifest), fold=0, validation=True)


def test_fold_reader_rejects_related_training_specimen(tmp_path):
    root = tmp_path / "data"
    _write_example(root, "train", "Blast_PCRM_R12-0001a")
    _write_example(root, "val", "Blast_PCRM_R12-0001b")
    config = {
        "root": str(root),
        "semantic": {
            "train_images": "semantic/images/train",
            "val_images": "semantic/images/val",
            "train_masks": "semantic/masks/train",
            "val_masks": "semantic/masks/val",
            "mask_filename": "{image_id} {class_name}_Mask.bmp",
        },
        "classes": [{"name": name} for name in ("ICM", "TE", "ZP")],
    }
    config_path = tmp_path / "related.yaml"
    config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    manifest = write_rows(
        tmp_path / "related_folds.csv",
        [{"image_id": "Blast_PCRM_R12-0001a", "specimen_group": "R12-0001", "fold": 0}],
    )
    with pytest.raises(ValueError, match="specimen group occurs"):
        records_for_fold(str(config_path), str(manifest), fold=0, validation=True)
