from __future__ import annotations

from dataclasses import dataclass
from typing import Any


MODEL_NAMES = ("unet_resnet34", "deeplabv3plus_resnet50", "segformer_b2")


def _torch():
    try:
        import torch
        return torch
    except ImportError as error:
        raise ImportError("Install the training extras: pip install -e '.[train]'") from error


def inflate_input_weight(weight, channels: int = 4):
    """Inflate RGB kernels and rescale them to preserve activation magnitude."""
    if weight.shape[1] != 3 or channels < 3:
        raise ValueError("Input inflation expects RGB weights and at least three target channels")
    torch = _torch()
    expanded = torch.empty((weight.shape[0], channels, *weight.shape[2:]), dtype=weight.dtype)
    expanded[:, :3] = weight
    for channel in range(3, channels):
        expanded[:, channel] = weight.mean(dim=1)
    return expanded * (3.0 / channels)


def replace_first_input_layer(module, channels: int) -> str:
    torch = _torch()
    for name, child in module.named_modules():
        if isinstance(child, torch.nn.Conv2d) and child.in_channels == 3:
            replacement = torch.nn.Conv2d(
                channels, child.out_channels, child.kernel_size, child.stride,
                child.padding, child.dilation, child.groups, child.bias is not None,
                child.padding_mode,
            )
            with torch.no_grad():
                replacement.weight.copy_(inflate_input_weight(child.weight, channels))
                if child.bias is not None:
                    replacement.bias.copy_(child.bias)
            parent = module
            parts = name.split(".")
            for part in parts[:-1]:
                parent = getattr(parent, part)
            setattr(parent, parts[-1], replacement)
            return name
    raise ValueError("No three-channel Conv2d input layer found")


class SMPWrapper:
    def __init__(self, model):
        torch = _torch()
        class Wrapped(torch.nn.Module):
            def __init__(self, inner):
                super().__init__()
                self.model = inner

            def forward(self, images):
                return self.model(images)

            def encoder_state_dict(self):
                return self.model.encoder.state_dict()

            def load_encoder_state_dict(self, state):
                return self.model.encoder.load_state_dict(state, strict=True)
        self.value = Wrapped(model)


class SegFormerWrapper:
    def __init__(self, model):
        torch = _torch()
        class Wrapped(torch.nn.Module):
            def __init__(self, inner):
                super().__init__()
                self.model = inner

            def forward(self, images):
                import torch.nn.functional as functional
                logits = self.model(pixel_values=images).logits
                return functional.interpolate(logits, images.shape[-2:], mode="bilinear", align_corners=False)

            def encoder_state_dict(self):
                return self.model.segformer.state_dict()

            def load_encoder_state_dict(self, state):
                return self.model.segformer.load_state_dict(state, strict=True)
        self.value = Wrapped(model)


def build_model(name: str, in_channels: int = 3, num_classes: int = 3, pretrained: bool = True):
    if name not in MODEL_NAMES:
        raise ValueError(f"Unknown model {name!r}; choose one of {MODEL_NAMES}")
    if name != "segformer_b2":
        try:
            import segmentation_models_pytorch as smp
        except ImportError as error:
            raise ImportError("segmentation-models-pytorch is required for CNN models") from error
        encoder_name = "resnet34" if name == "unet_resnet34" else "resnet50"
        cls = smp.Unet if name == "unet_resnet34" else smp.DeepLabV3Plus
        build_channels = 3 if pretrained and in_channels != 3 else in_channels
        model = cls(
            encoder_name=encoder_name,
            encoder_weights="imagenet" if pretrained else None,
            in_channels=build_channels,
            classes=num_classes,
            activation=None,
        )
        if build_channels != in_channels:
            replace_first_input_layer(model.encoder, in_channels)
        return SMPWrapper(model).value

    try:
        from transformers import SegformerConfig, SegformerForSemanticSegmentation
    except ImportError as error:
        raise ImportError("transformers is required for SegFormer") from error
    checkpoint = "nvidia/mit-b2"
    if pretrained:
        model = SegformerForSemanticSegmentation.from_pretrained(
            checkpoint, num_labels=num_classes, ignore_mismatched_sizes=True
        )
    else:
        # Checkpoint inference only needs the architecture config. Force local
        # cache use so evaluation never depends on network availability.
        config = SegformerConfig.from_pretrained(
            checkpoint, num_labels=num_classes, local_files_only=True
        )
        model = SegformerForSemanticSegmentation(config)
    if in_channels != 3:
        replace_first_input_layer(model.segformer, in_channels)
        model.config.num_channels = in_channels
    return SegFormerWrapper(model).value


def parameter_count(model) -> int:
    return sum(parameter.numel() for parameter in model.parameters())
