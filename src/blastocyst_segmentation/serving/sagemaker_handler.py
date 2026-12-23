from __future__ import annotations

import base64
import io
import json

import numpy as np
from PIL import Image

from .. import CLASSES
from .predictor import load_predictor


def model_fn(model_dir):
    return load_predictor(model_dir)


def input_fn(request_body, content_type):
    media_type = content_type.split(";", 1)[0].strip().lower()
    if not (media_type.startswith("image/") or media_type == "application/x-image"):
        raise ValueError(f"Unsupported content type: {content_type}")
    return request_body


def predict_fn(input_data, model):
    return model.predict(input_data)


def output_fn(prediction, accept):
    if accept.split(";", 1)[0].strip().lower() != "application/json":
        raise ValueError(f"Unsupported accept type: {accept}")
    masks = {}
    for name, mask in zip(CLASSES, prediction.masks):
        buffer = io.BytesIO()
        Image.fromarray(np.asarray(mask, dtype=np.uint8) * 255).save(buffer, format="PNG")
        masks[name] = base64.b64encode(buffer.getvalue()).decode("ascii")
    return json.dumps({"masks": masks, "overlay": base64.b64encode(prediction.overlay).decode("ascii"),
                       "metrics": prediction.metrics, "confidence": prediction.confidence})
