from __future__ import annotations

import csv
import hashlib
import re
from collections import Counter
from pathlib import Path
from typing import Iterable

import numpy as np
from sklearn.model_selection import GroupKFold, train_test_split


SPECIMEN_PATTERN = re.compile(r"(R\d{2}-\d{4}|\d{7})", re.IGNORECASE)


def specimen_group(image_id: str) -> str:
    match = SPECIMEN_PATTERN.search(image_id)
    return (match.group(1) if match else image_id).upper()


def write_rows(path: str | Path, rows: Iterable[dict]) -> Path:
    rows = list(rows)
    if not rows:
        raise ValueError("Cannot write an empty manifest")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return path


def read_rows(path: str | Path) -> list[dict[str, str]]:
    with Path(path).open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def manifest_hash(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]


def make_group_folds(image_ids: list[str], n_splits: int = 5) -> list[dict]:
    groups = np.asarray([specimen_group(item) for item in image_ids])
    if len(set(groups)) < n_splits:
        raise ValueError(f"Need at least {n_splits} specimen groups")
    folds = np.full(len(image_ids), -1, dtype=int)
    splitter = GroupKFold(n_splits=n_splits)
    for fold, (_, validation) in enumerate(splitter.split(image_ids, groups=groups)):
        folds[validation] = fold
    return [
        {"image_id": image_id, "specimen_group": group, "fold": int(fold)}
        for image_id, group, fold in zip(image_ids, groups, folds)
    ]


def make_patient_splits(
    patient_ids: list[str], strata: list[int] | None = None, seed: int = 42
) -> list[dict]:
    """Create deterministic 70/15/15 patient splits and nested train fractions."""
    if len(set(patient_ids)) != len(patient_ids):
        raise ValueError("Patient identifiers must be unique")
    indices = np.arange(len(patient_ids))
    stratify = strata if strata and min(Counter(strata).values()) >= 2 else None
    try:
        train_idx, remainder = train_test_split(
            indices, test_size=0.30, random_state=seed, stratify=stratify
        )
    except ValueError:
        train_idx, remainder = train_test_split(indices, test_size=0.30, random_state=seed)
        stratify = None
    remainder_strata = [strata[i] for i in remainder] if stratify is not None else None
    try:
        val_idx, test_idx = train_test_split(
            remainder, test_size=0.50, random_state=seed, stratify=remainder_strata,
        )
    except ValueError:
        val_idx, test_idx = train_test_split(remainder, test_size=0.50, random_state=seed)
    rng = np.random.default_rng(seed)
    ordered_train = rng.permutation(train_idx)
    train_rank = {int(index): rank for rank, index in enumerate(ordered_train)}
    split_by_index = {int(i): "train" for i in train_idx}
    split_by_index.update({int(i): "val" for i in val_idx})
    split_by_index.update({int(i): "test" for i in test_idx})
    return [
        {
            "patient_id": patient_id,
            "split": split_by_index[index],
            "train_rank": train_rank.get(index, ""),
        }
        for index, patient_id in enumerate(patient_ids)
    ]


def select_train_fraction(rows: list[dict], fraction: float) -> set[str]:
    if not 0 < fraction <= 1:
        raise ValueError("Training fraction must be in (0, 1]")
    train = sorted(
        (row for row in rows if row["split"] == "train"),
        key=lambda row: int(row["train_rank"]),
    )
    count = max(1, int(np.ceil(len(train) * fraction)))
    return {row["patient_id"] for row in train[:count]}
