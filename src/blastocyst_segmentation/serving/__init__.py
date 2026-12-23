"""Single-image segmentation for local and hosted inference."""

from .predictor import PredictionResult, Predictor, load_predictor

__all__ = ["PredictionResult", "Predictor", "load_predictor"]
