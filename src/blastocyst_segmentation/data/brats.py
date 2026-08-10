from __future__ import annotations

import csv
from functools import lru_cache
from pathlib import Path

import nibabel as nib
import numpy as np

from .manifests import read_rows
from .transforms import normalize_channels


REGION_LABELS = {"WT": (1, 2, 4), "TC": (1, 4), "ET": (4,)}


def brats_regions(labels: np.ndarray) -> np.ndarray:
    return np.stack([np.isin(labels, values) for values in REGION_LABELS.values()]).astype(np.uint8)


def discover_patients(root: str | Path, modalities=("t1", "t1ce", "t2", "flair")) -> list[dict]:
    records = []
    for directory in sorted(path for path in Path(root).iterdir() if path.is_dir()):
        patient_id = directory.name
        files = {name: directory / f"{patient_id}_{name}.nii.gz" for name in modalities}
        files["seg"] = directory / f"{patient_id}_seg.nii.gz"
        if all(path.exists() for path in files.values()):
            records.append({"patient_id": patient_id, **{key: str(value) for key, value in files.items()}})
    return records


def build_slice_rows(patients: list[dict]) -> tuple[list[dict], list[int]]:
    rows, burden_strata = [], []
    for patient in patients:
        images = [nib.load(patient[name]) for name in ("t1", "t1ce", "t2", "flair", "seg")]
        shapes = {image.shape for image in images}
        if len(shapes) != 1:
            raise ValueError(f"Misaligned shapes for {patient['patient_id']}: {sorted(shapes)}")
        if any(not np.allclose(images[0].affine, image.affine) for image in images[1:]):
            raise ValueError(f"Misaligned affines for {patient['patient_id']}")
        labels = np.asarray(images[-1].dataobj, dtype=np.uint8)
        unexpected = set(np.unique(labels).tolist()) - {0, 1, 2, 4}
        if unexpected:
            raise ValueError(f"Unexpected labels for {patient['patient_id']}: {sorted(unexpected)}")
        brain = np.asarray(images[3].dataobj) != 0
        tumor_voxels = int(np.count_nonzero(labels))
        burden_strata.append(int(np.log10(max(tumor_voxels, 1))))
        for slice_index in range(labels.shape[2]):
            rows.append({
                "patient_id": patient["patient_id"],
                "slice_index": slice_index,
                "has_tumor": int(np.any(labels[:, :, slice_index] > 0)),
                "has_brain": int(np.any(brain[:, :, slice_index])),
            })
    return rows, burden_strata


@lru_cache(maxsize=2)
def _load_patient(paths: tuple[str, ...]) -> tuple[np.ndarray, np.ndarray]:
    images = np.stack([np.asarray(nib.load(path).dataobj, dtype=np.float32) for path in paths[:-1]], -1)
    labels = np.asarray(nib.load(paths[-1]).dataobj, dtype=np.uint8)
    return normalize_channels(images, nonzero=True), labels


class BratsSliceDataset:
    def __init__(self, patients: list[dict], slice_rows: list[dict], image_size: int = 256, training=False):
        try:
            import torch
            import torch.nn.functional as functional
        except ImportError as error:
            raise ImportError("Install the training extras: pip install -e '.[train]'") from error
        self.torch, self.functional = torch, functional
        self.patients = {row["patient_id"]: row for row in patients}
        self.rows, self.image_size, self.training = slice_rows, image_size, training

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, index):
        row = self.rows[index]
        patient = self.patients[row["patient_id"]]
        paths = tuple(patient[name] for name in ("t1", "t1ce", "t2", "flair", "seg"))
        image, labels = _load_patient(paths)
        z = int(row["slice_index"])
        image = self.torch.from_numpy(image[:, :, z].transpose(2, 0, 1).copy()).float()
        mask = self.torch.from_numpy(brats_regions(labels[:, :, z]).copy()).float()
        pad_h, pad_w = self.image_size - image.shape[1], self.image_size - image.shape[2]
        if pad_h < 0 or pad_w < 0:
            image = self.functional.interpolate(image[None], (self.image_size,) * 2, mode="bilinear")[0]
            mask = self.functional.interpolate(mask[None], (self.image_size,) * 2, mode="nearest")[0]
        else:
            padding = (pad_w // 2, pad_w - pad_w // 2, pad_h // 2, pad_h - pad_h // 2)
            image, mask = self.functional.pad(image, padding), self.functional.pad(mask, padding)
        if self.training and self.torch.rand(()) < 0.5:
            image, mask = image.flip(-1), mask.flip(-1)
        if self.training:
            angle = float(self.torch.empty(()).uniform_(-10, 10)) * np.pi / 180
            scale = float(self.torch.empty(()).uniform_(0.9, 1.1))
            cosine, sine = np.cos(angle) / scale, np.sin(angle) / scale
            theta = image.new_tensor([[cosine, -sine, 0], [sine, cosine, 0]])[None]
            grid = self.functional.affine_grid(theta, image[None].shape, align_corners=False)
            image = self.functional.grid_sample(image[None], grid, mode="bilinear", align_corners=False)[0]
            mask = self.functional.grid_sample(mask[None], grid, mode="nearest", align_corners=False)[0]
            image = image * self.torch.empty(4, 1, 1).uniform_(0.9, 1.1)
            if self.torch.rand(()) < 0.3:
                image = image + self.torch.randn_like(image) * 0.03
            if self.torch.rand(()) < 0.15:
                image[self.torch.randint(0, 4, ())] = 0
        return {"image": image, "mask": mask, "id": row["patient_id"], "slice": z}


def read_slice_manifest(path: str | Path) -> list[dict]:
    with Path(path).open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))
