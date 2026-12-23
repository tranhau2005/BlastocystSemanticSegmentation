from __future__ import annotations

import io
import json
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import torch
from PIL import Image
from scipy.ndimage import binary_fill_holes, find_objects, label

from .. import CLASSES
from ..data.transforms import pad_resize
from ..models.factory import SegFormerWrapper


@dataclass
class PredictionResult:
    masks: np.ndarray
    overlay: bytes
    metrics: dict
    confidence: dict


def preprocess(image: Image.Image, mean, std, image_size: int = 384) -> torch.Tensor:
    """Apply the same RGB, padding and normalization steps as the dataset."""
    array = pad_resize(np.asarray(image.convert("RGB")), image_size).astype(np.float32) / 255.0
    array = (array - np.asarray(mean, dtype=np.float32)) / np.maximum(np.asarray(std, dtype=np.float32), 1e-6)
    return torch.from_numpy(array.transpose(2, 0, 1)).unsqueeze(0)


def undo_pad_resize(array: np.ndarray, original_shape: tuple[int, int], nearest: bool = False) -> np.ndarray:
    """Remove the padding from one square channel and resize to (height, width)."""
    height, width = original_shape
    if array.ndim != 2 or array.shape[0] != array.shape[1] or min(height, width) <= 0:
        raise ValueError("Expected a square 2-D array and positive original dimensions")
    size = array.shape[0]
    scale = min(size / height, size / width)
    new_width, new_height = max(1, round(width * scale)), max(1, round(height * scale))
    top, left = (size - new_height) // 2, (size - new_width) // 2
    cropped = array[top:top + new_height, left:left + new_width]
    if cropped.dtype == bool:
        cropped = cropped.astype(np.uint8)
    resampling = Image.Resampling.NEAREST if nearest else Image.Resampling.BILINEAR
    return np.asarray(Image.fromarray(cropped).resize((width, height), resampling))


def _perimeter(mask: np.ndarray) -> float:
    # Correct the 4-connected grid-edge length for the average orientation of
    # a curved contour; this approximates circular boundaries in pixel units.
    padded = np.pad(mask.astype(np.int8), 1)
    edges = np.abs(np.diff(padded, axis=0)).sum() + np.abs(np.diff(padded, axis=1)).sum()
    return float(edges * math.pi / 4)


def _mean_thickness(mask: np.ndarray) -> float:
    """Area divided by the mean outer/inner contour length of each component."""
    components, _ = label(mask)
    total_length = 0.0
    for index, bounds in enumerate(find_objects(components), start=1):
        if bounds is None:
            continue
        component = components[bounds] == index
        filled = binary_fill_holes(component)
        outer = _perimeter(filled)
        holes = filled & ~component
        inner = _perimeter(holes) if holes.any() else 0.0
        total_length += (outer + inner) / 2 if inner else outer
    return float(mask.sum() / total_length) if total_length else 0.0


def compute_metrics(masks: np.ndarray) -> dict:
    """Return areas in px² and approximate lengths in px, without physical scaling."""
    masks = np.asarray(masks, dtype=bool)
    if masks.ndim != 3 or masks.shape[0] != 3:
        raise ValueError("Expected three channels of masks")
    areas = {name: int(masks[i].sum()) for i, name in enumerate(CLASSES)}
    denominator = areas["ICM"] + areas["TE"]
    # Fill the outer segmentation so luminal holes are part of the blastocyst.
    occupied = binary_fill_holes(np.any(masks, axis=0))
    return {
        "area_px": areas,
        "icm_fraction": areas["ICM"] / denominator if denominator else None,
        "mean_thickness_px": {name: _mean_thickness(masks[i]) for i, name in enumerate(CLASSES) if name in ("TE", "ZP")},
        "equivalent_diameter_px": 2 * math.sqrt(float(occupied.sum()) / math.pi),
    }


def compute_confidence(probabilities: np.ndarray, tau: float = 0.5) -> dict:
    """Compute per-class ambiguity relative to predicted foreground, clipped to [0, 1]."""
    probabilities = np.asarray(probabilities)
    if probabilities.ndim != 3 or probabilities.shape[0] != 3 or not np.isfinite(probabilities).all():
        raise ValueError("Expected three finite probability channels")
    if not 0 <= tau <= 1 or np.any((probabilities < 0) | (probabilities > 1)):
        raise ValueError("Probabilities and tau must be between zero and one")
    foreground = probabilities >= 0.5
    ambiguity = {}
    for i, name in enumerate(CLASSES):
        pixels = int(foreground[i].sum())
        ambiguous = int(((probabilities[i] > 0.3) & (probabilities[i] < 0.7)).sum())
        ambiguity[name] = min(1.0, ambiguous / pixels) if pixels else 1.0
    confidence = 1.0 - max(ambiguity.values())
    empty_classes = [name for name, present in zip(CLASSES, foreground.reshape(3, -1).any(axis=1)) if not present]
    return {"confidence": confidence, "ambiguity": ambiguity, "empty_classes": empty_classes,
            "needs_review": bool(confidence < tau or empty_classes)}


def render_overlay(image: Image.Image, masks: np.ndarray) -> bytes:
    """Blend each multilabel mask with a distinct color and encode a PNG."""
    original = np.asarray(image.convert("RGB"), dtype=np.float32)
    result = original.copy()
    for mask, color in zip(masks, ((255, 70, 70), (60, 220, 90), (70, 130, 255))):
        result[mask] = result[mask] * 0.55 + np.asarray(color) * 0.45
    buffer = io.BytesIO()
    Image.fromarray(result.clip(0, 255).astype(np.uint8)).save(buffer, format="PNG")
    return buffer.getvalue()


class Predictor:
    def __init__(self, model: torch.nn.Module, mean, std, image_size: int = 384,
                 tau: float = 0.5, device: str | torch.device = "cpu") -> None:
        self.device = torch.device(device)
        self.model = model.to(self.device).eval()
        self.mean, self.std = np.asarray(mean, dtype=np.float32), np.asarray(std, dtype=np.float32)
        self.image_size, self.tau = image_size, tau

    def predict(self, image_bytes: bytes) -> PredictionResult:
        with Image.open(io.BytesIO(image_bytes)) as source:
            image = source.convert("RGB")
        tensor = preprocess(image, self.mean, self.std, self.image_size).to(self.device)
        with torch.inference_mode():
            probabilities = torch.sigmoid(self.model(tensor))[0].cpu().numpy()
        shape = (image.height, image.width)
        masks = np.stack([undo_pad_resize(p >= 0.5, shape, nearest=True).astype(bool) for p in probabilities])
        original_probs = np.stack([undo_pad_resize(p, shape) for p in probabilities])
        confidence = compute_confidence(original_probs, self.tau)
        # Include empty classes from both restored probabilities and returned masks.
        empty_masks = {name for name, present in zip(CLASSES, masks.reshape(3, -1).any(axis=1)) if not present}
        confidence["empty_classes"] = [name for name in CLASSES if name in empty_masks or name in confidence["empty_classes"]]
        confidence["needs_review"] = bool(confidence["needs_review"] or empty_masks)
        return PredictionResult(masks, render_overlay(image, masks), compute_metrics(masks), confidence)


def predict(predictor: Predictor, image_bytes: bytes) -> PredictionResult:
    return predictor.predict(image_bytes)


def load_predictor(model_dir: str | Path, device: str | torch.device = "cpu") -> Predictor:
    """Load weights and SegFormer architecture using only files in model_dir."""
    from transformers import SegformerConfig, SegformerForSemanticSegmentation

    model_dir = Path(model_dir)
    checkpoint = torch.load(model_dir / "final.pt", map_location="cpu", weights_only=False)
    metadata = checkpoint["metadata"]
    if metadata.get("model") != "segformer_b2" or tuple(metadata["classes"]) != CLASSES:
        raise ValueError("Checkpoint is not the expected three-class SegFormer")
    config = SegformerConfig.from_pretrained(model_dir / "config", local_files_only=True)
    config.num_labels = len(CLASSES)
    model = SegFormerWrapper(SegformerForSemanticSegmentation(config)).value
    model.load_state_dict(checkpoint["model_state"], strict=True)
    settings_path = model_dir / "serving.json"
    settings = json.loads(settings_path.read_text(encoding="utf-8")) if settings_path.exists() else {}
    return Predictor(model, metadata["normalization_mean"], metadata["normalization_std"],
                     image_size=settings.get("image_size", 384), tau=settings.get("tau", 0.5), device=device)
