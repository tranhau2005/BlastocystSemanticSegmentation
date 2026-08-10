from __future__ import annotations

import csv
from collections import defaultdict
from pathlib import Path

import numpy as np

from .metrics import region_metrics


def evaluate_brats_volumes(model, loader, output_csv: str | Path, threshold: float = 0.5):
    import torch
    device = next(model.parameters()).device
    volumes = defaultdict(list)
    model.eval()
    with torch.no_grad():
        for batch in loader:
            probabilities = torch.sigmoid(model(batch["image"].to(device))).cpu().numpy()
            targets = batch["mask"].numpy()
            for index, patient_id in enumerate(batch["id"]):
                slice_index = int(batch["slice"][index])
                volumes[patient_id].append((slice_index, probabilities[index] >= threshold, targets[index] > 0.5))
    rows = []
    for patient_id, slices in sorted(volumes.items()):
        slices.sort(key=lambda item: item[0])
        prediction = np.stack([item[1] for item in slices], axis=-1)
        target = np.stack([item[2] for item in slices], axis=-1)
        rows.append({"patient_id": patient_id, **region_metrics(prediction, target)})
    output_csv = Path(output_csv); output_csv.parent.mkdir(parents=True, exist_ok=True)
    with output_csv.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader(); writer.writerows(rows)
    return rows
