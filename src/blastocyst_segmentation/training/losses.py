from __future__ import annotations


def soft_dice_loss(logits, targets, epsilon: float = 1e-6):
    import torch
    probabilities = torch.sigmoid(logits)
    dimensions = tuple(range(2, targets.ndim))
    intersection = (probabilities * targets).sum(dimensions)
    denominator = probabilities.sum(dimensions) + targets.sum(dimensions)
    return (1 - ((2 * intersection + epsilon) / (denominator + epsilon))).mean()


def combined_loss(logits, targets, dice_weight=0.5, bce_weight=0.5):
    import torch.nn.functional as functional
    return dice_weight * soft_dice_loss(logits, targets) + bce_weight * functional.binary_cross_entropy_with_logits(logits, targets)
