from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

from ..config import load_config, resolve_path
from .manifests import read_rows, specimen_group
from .transforms import pad_resize, paired_augment


def channel_stats(records: list[dict]) -> tuple[np.ndarray, np.ndarray]:
    total = np.zeros(3, dtype=np.float64)
    squared = np.zeros(3, dtype=np.float64)
    pixels = 0
    for record in records:
        image = np.asarray(Image.open(record["image_path"]).convert("RGB"), dtype=np.float64) / 255.0
        total += image.sum(axis=(0, 1)); squared += np.square(image).sum(axis=(0, 1))
        pixels += image.shape[0] * image.shape[1]
    mean = total / pixels
    std = np.sqrt(np.maximum(squared / pixels - np.square(mean), 1e-12))
    return mean.astype(np.float32), std.astype(np.float32)


def discover_blastocyst(
    config_path: str | Path, splits: tuple[str, ...] = ("train", "val")
) -> list[dict]:
    config_path = Path(config_path)
    config = load_config(config_path)
    root = resolve_path(config["root"])
    semantic = config["semantic"]
    classes = [item["name"] for item in config["classes"]]
    records = []
    unknown = set(splits) - {"train", "val"}
    if unknown:
        raise ValueError(f"Unknown blastocyst split(s): {sorted(unknown)}")
    for original_split in splits:
        image_dir = root / semantic[f"{original_split}_images"]
        mask_dir = root / semantic[f"{original_split}_masks"]
        for image_path in sorted(image_dir.glob("*")):
            if not image_path.is_file():
                continue
            masks = []
            for name in classes:
                filename = semantic["mask_filename"].format(image_id=image_path.stem, class_name=name)
                flat_path = mask_dir / filename
                masks.append(flat_path if flat_path.exists() else mask_dir / name / filename)
            if not all(path.exists() for path in masks):
                missing = [str(path) for path in masks if not path.exists()]
                raise FileNotFoundError(f"Missing masks for {image_path}: {missing}")
            records.append({
                "image_id": image_path.stem,
                "image_path": str(image_path),
                "mask_paths": [str(path) for path in masks],
                "original_split": original_split,
            })
    return records


def audit_blastocyst(records: list[dict]) -> None:
    for record in records:
        with Image.open(record["image_path"]) as source:
            image_size = source.size
        for mask_path in record["mask_paths"]:
            with Image.open(mask_path) as source:
                if source.size != image_size:
                    raise ValueError(f"Image/mask shape mismatch for {record['image_id']}: {mask_path}")
                values = set(np.unique(np.asarray(source.convert("L"))).tolist())
            if not values <= {0, 255}:
                raise ValueError(f"Non-binary mask {mask_path}: values={sorted(values)}")


class BlastocystDataset:
    def __init__(
        self,
        records: list[dict],
        image_size: int = 256,
        training: bool = False,
        mean: np.ndarray | None = None,
        std: np.ndarray | None = None,
    ) -> None:
        try:
            import torch
        except ImportError as error:
            raise ImportError("Install the training extras: pip install -e '.[train]'") from error
        self.torch = torch
        self.records = records
        self.image_size = image_size
        self.training = training
        self.mean = np.asarray(mean if mean is not None else (0.5,) * 3, dtype=np.float32)
        self.std = np.asarray(std if std is not None else (0.25,) * 3, dtype=np.float32)

    def __len__(self) -> int:
        return len(self.records)

    def __getitem__(self, index: int):
        record = self.records[index]
        image = np.asarray(Image.open(record["image_path"]).convert("RGB"))
        masks = np.stack([
            np.asarray(Image.open(path).convert("L")) > 0 for path in record["mask_paths"]
        ]).astype(np.uint8)
        image = pad_resize(image, self.image_size)
        masks = np.stack([pad_resize(mask, self.image_size, nearest=True) for mask in masks])
        if self.training:
            image, masks = paired_augment(image, masks)
        image = image.astype(np.float32) / 255.0
        image = (image - self.mean) / np.maximum(self.std, 1e-6)
        image_tensor = self.torch.from_numpy(image.transpose(2, 0, 1)).float()
        mask_tensor = self.torch.from_numpy(masks.astype(np.float32))
        return {"image": image_tensor, "mask": mask_tensor, "id": record["image_id"]}


def records_in_manifest(config_path: str, manifest_path: str) -> list[dict]:
    # Cross-validation is restricted to the development/training partition. The
    # configured `val` directory is a frozen test set and must never enter a fold.
    records = {
        record["image_id"]: record
        for record in discover_blastocyst(config_path, splits=("train",))
    }
    rows = read_rows(manifest_path)
    manifest_ids = [row["image_id"] for row in rows]
    if len(manifest_ids) != len(set(manifest_ids)):
        raise ValueError("Fold manifest contains duplicate image IDs")
    unknown_ids = {row["image_id"] for row in rows} - set(records)
    if unknown_ids:
        raise ValueError(
            "Fold manifest contains images outside the training split. "
            "Regenerate it with `blastocyst-seg prepare-blastocyst`. "
            f"Examples: {sorted(unknown_ids)[:3]}"
        )
    held_out_groups = {
        specimen_group(record["image_id"])
        for record in discover_blastocyst(config_path, splits=("val",))
    }
    leaking_ids = [
        image_id for image_id in manifest_ids
        if specimen_group(image_id) in held_out_groups
    ]
    if leaking_ids:
        raise ValueError(
            "Fold manifest contains training images whose specimen group occurs "
            "in the held-out test set. Regenerate it with "
            "`blastocyst-seg prepare-blastocyst`. "
            f"Examples: {sorted(leaking_ids)[:3]}"
        )
    return [records[image_id] for image_id in manifest_ids]


def records_for_fold(config_path: str, manifest_path: str, fold: int, validation: bool):
    records = {record["image_id"]: record for record in records_in_manifest(config_path, manifest_path)}
    rows = read_rows(manifest_path)
    selected = []
    for row in rows:
        is_validation = int(row["fold"]) == fold
        if is_validation == validation:
            selected.append(records[row["image_id"]])
    return selected
