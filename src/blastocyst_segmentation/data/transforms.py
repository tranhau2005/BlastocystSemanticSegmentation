from __future__ import annotations

import random

import numpy as np
from PIL import Image, ImageEnhance


def pad_resize(array: np.ndarray, size: int, nearest: bool = False) -> np.ndarray:
    """Aspect-ratio preserving resize followed by symmetric zero padding."""
    height, width = array.shape[:2]
    scale = min(size / height, size / width)
    new_size = (max(1, round(width * scale)), max(1, round(height * scale)))
    resample = Image.Resampling.NEAREST if nearest else Image.Resampling.BILINEAR
    image = Image.fromarray(array).resize(new_size, resample=resample)
    result_shape = (size, size) + (() if array.ndim == 2 else (array.shape[2],))
    result = np.zeros(result_shape, dtype=np.asarray(image).dtype)
    top = (size - new_size[1]) // 2
    left = (size - new_size[0]) // 2
    result[top : top + new_size[1], left : left + new_size[0]] = np.asarray(image)
    return result


def paired_augment(image: np.ndarray, masks: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    if random.random() < 0.5:
        image, masks = np.flip(image, 1), np.flip(masks, 2)
    if random.random() < 0.2:
        image, masks = np.flip(image, 0), np.flip(masks, 1)
    if random.random() < 0.4:
        angle = random.uniform(-15, 15)
        image = np.asarray(Image.fromarray(image).rotate(angle, resample=Image.Resampling.BILINEAR))
        masks = np.stack([
            np.asarray(Image.fromarray(mask).rotate(angle, resample=Image.Resampling.NEAREST))
            for mask in masks
        ])
    if random.random() < 0.5:
        pil = Image.fromarray(np.asarray(image, dtype=np.uint8))
        pil = ImageEnhance.Brightness(pil).enhance(random.uniform(0.85, 1.15))
        pil = ImageEnhance.Contrast(pil).enhance(random.uniform(0.85, 1.15))
        image = np.asarray(pil)
    return np.ascontiguousarray(image), np.ascontiguousarray(masks)


def normalize_channels(image: np.ndarray, nonzero: bool = False) -> np.ndarray:
    image = image.astype(np.float32, copy=True)
    for channel in range(image.shape[-1]):
        values = image[..., channel]
        background = values == 0
        selected = values[values != 0] if nonzero else values.reshape(-1)
        if selected.size:
            std = max(float(selected.std()), 1e-6)
            image[..., channel] = (values - float(selected.mean())) / std
            if nonzero:
                image[..., channel][background] = 0
    return image
