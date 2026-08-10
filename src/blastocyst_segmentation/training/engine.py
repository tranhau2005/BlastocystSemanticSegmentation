from __future__ import annotations

import csv
import json
import os
import random
import time
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

from .losses import combined_loss


def _base_model(model):
    return model.module if hasattr(model, "module") else model


@dataclass
class TrainingSettings:
    epochs: int = 100
    learning_rate: float = 3e-4
    weight_decay: float = 1e-4
    patience: int = 15
    amp: bool = True
    dice_weight: float = 0.5
    bce_weight: float = 0.5
    resume: bool = True
    tf32: bool = False
    cudnn_benchmark: bool = False


def seed_everything(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    try:
        import torch
        torch.manual_seed(seed)
        torch.cuda.manual_seed_all(seed)
    except ImportError:
        pass


def _epoch(model, loader, device, settings, optimizer=None, scaler=None):
    import torch
    training = optimizer is not None
    model.train(training)
    totals = {"loss": 0.0, "intersection": np.zeros(3), "denominator": np.zeros(3)}
    context = torch.enable_grad if training else torch.no_grad
    with context():
        for batch in loader:
            images, targets = batch["image"].to(device), batch["mask"].to(device)
            if training:
                optimizer.zero_grad(set_to_none=True)
            with torch.autocast(device_type=device.type, enabled=settings.amp and device.type == "cuda"):
                logits = model(images)
                loss = combined_loss(logits, targets, settings.dice_weight, settings.bce_weight)
            if training:
                scaler.scale(loss).backward()
                scaler.step(optimizer)
                scaler.update()
            predictions = torch.sigmoid(logits) >= 0.5
            reduce_dims = (0, 2, 3)
            totals["intersection"] += (predictions * targets.bool()).sum(reduce_dims).cpu().numpy()
            totals["denominator"] += (predictions.sum(reduce_dims) + targets.sum(reduce_dims)).cpu().numpy()
            totals["loss"] += loss.detach().item() * len(images)
    dice = np.divide(2 * totals["intersection"], totals["denominator"], out=np.ones(3), where=totals["denominator"] > 0)
    return {
        "loss": totals["loss"] / len(loader.dataset),
        "dice_0": dice[0], "dice_1": dice[1], "dice_2": dice[2],
        "macro_dice": float(dice.mean()),
    }


def fit(
    model,
    train_loader,
    validation_loader,
    output_dir: str | Path,
    settings: TrainingSettings,
    metadata: dict,
    seed: int = 42,
    validation_metric_fn=None,
) -> dict:
    import torch
    seed_everything(seed)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    if device.type == "cuda":
        torch.backends.cuda.matmul.allow_tf32 = settings.tf32
        torch.backends.cudnn.allow_tf32 = settings.tf32
        torch.backends.cudnn.benchmark = settings.cudnn_benchmark
    model.to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=settings.learning_rate, weight_decay=settings.weight_decay)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=settings.epochs)
    scaler = torch.amp.GradScaler("cuda", enabled=settings.amp and device.type == "cuda")
    best, stale, history, start_epoch = -1.0, 0, [], 0
    last_path = output_dir / "last.pt"
    history_path = output_dir / "history.csv"
    if settings.resume and last_path.exists():
        checkpoint = torch.load(last_path, map_location=device, weights_only=False)
        saved_settings = checkpoint.get("settings", {})
        current_settings = asdict(settings)
        comparable_keys = set(current_settings) - {"resume"}
        if any(saved_settings.get(key, current_settings[key]) != current_settings[key] for key in comparable_keys):
            raise ValueError(
                f"Cannot resume {output_dir}: training settings changed. "
                "Use a new output_dir or restore the original settings."
            )
        if checkpoint.get("metadata") != metadata:
            raise ValueError(f"Cannot resume {output_dir}: experiment metadata changed")
        _base_model(model).load_state_dict(checkpoint["model_state"])
        optimizer.load_state_dict(checkpoint["optimizer_state"])
        scheduler.load_state_dict(checkpoint["scheduler_state"])
        if checkpoint.get("scaler_state"):
            scaler.load_state_dict(checkpoint["scaler_state"])
        start_epoch = int(checkpoint["epoch"])
        if history_path.exists():
            with history_path.open(newline="", encoding="utf-8") as stream:
                history = [
                    {key: int(value) if key == "epoch" else float(value) for key, value in row.items()}
                    for row in csv.DictReader(stream)
                ]
        if history:
            scores = [row["val_macro_dice"] for row in history]
            best_index = int(np.argmax(scores))
            best = scores[best_index]
            stale = len(history) - best_index - 1
        print(
            f"Resuming {output_dir} at epoch {start_epoch + 1}/{settings.epochs} "
            f"(best Dice={best:.4f}, stale={stale}/{settings.patience})",
            flush=True,
        )
    for epoch in range(start_epoch, settings.epochs):
        started = time.perf_counter()
        train_metrics = _epoch(model, train_loader, device, settings, optimizer, scaler)
        validation_metrics = _epoch(model, validation_loader, device, settings)
        if validation_metric_fn is not None:
            validation_metrics["macro_dice"] = float(validation_metric_fn(model))
        scheduler.step()
        row = {"epoch": epoch + 1, "seconds": time.perf_counter() - started,
               **{f"train_{k}": v for k, v in train_metrics.items()},
               **{f"val_{k}": v for k, v in validation_metrics.items()}}
        history.append(row)
        print(
            f"[{output_dir}] epoch {epoch + 1:03d}/{settings.epochs} "
            f"train_loss={train_metrics['loss']:.4f} "
            f"val_loss={validation_metrics['loss']:.4f} "
            f"val_dice={validation_metrics['macro_dice']:.4f} "
            f"lr={optimizer.param_groups[0]['lr']:.2e} "
            f"time={row['seconds']:.1f}s",
            flush=True,
        )
        checkpoint = {
            "model_state": _base_model(model).state_dict(), "optimizer_state": optimizer.state_dict(),
            "scheduler_state": scheduler.state_dict(), "epoch": epoch + 1, "seed": seed,
            "scaler_state": scaler.state_dict(), "settings": asdict(settings), "metadata": metadata,
        }
        torch.save(checkpoint, output_dir / "last.pt")
        if validation_metrics["macro_dice"] > best:
            best, stale = validation_metrics["macro_dice"], 0
            torch.save(checkpoint, output_dir / "best.pt")
            torch.save({"encoder_state": _base_model(model).encoder_state_dict(), "metadata": metadata}, output_dir / "encoder.pt")
        else:
            stale += 1
        with history_path.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(history[0]))
            writer.writeheader(); writer.writerows(history)
        if stale >= settings.patience:
            print(f"Early stopping {output_dir} after {stale} epochs without improvement", flush=True)
            break
    result = {
        "best_macro_dice": best,
        "best_epoch": history[int(np.argmax([r["val_macro_dice"] for r in history]))]["epoch"],
        "parameters": sum(parameter.numel() for parameter in _base_model(model).parameters()),
    }
    (output_dir / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


def fit_fixed(model, train_loader, output_dir, settings: TrainingSettings, metadata: dict, seed=42):
    """Retrain a selected architecture on all development data for a fixed epoch count."""
    import torch
    seed_everything(seed)
    output_dir = Path(output_dir); output_dir.mkdir(parents=True, exist_ok=True)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    if device.type == "cuda":
        torch.backends.cuda.matmul.allow_tf32 = settings.tf32
        torch.backends.cudnn.allow_tf32 = settings.tf32
        torch.backends.cudnn.benchmark = settings.cudnn_benchmark
    model.to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=settings.learning_rate, weight_decay=settings.weight_decay)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=settings.epochs)
    scaler = torch.amp.GradScaler("cuda", enabled=settings.amp and device.type == "cuda")
    history, start_epoch = [], 0
    last_path = output_dir / "last.pt"
    history_path = output_dir / "history.csv"
    if settings.resume and last_path.exists():
        checkpoint = torch.load(last_path, map_location=device, weights_only=False)
        saved_settings = checkpoint.get("settings", {})
        current_settings = asdict(settings)
        settings_changed = any(
            saved_settings.get(key, current_settings[key]) != current_settings[key]
            for key in set(current_settings) - {"resume"}
        )
        if settings_changed or checkpoint.get("metadata") != metadata:
            raise ValueError(f"Cannot resume {output_dir}: settings or metadata changed")
        _base_model(model).load_state_dict(checkpoint["model_state"])
        optimizer.load_state_dict(checkpoint["optimizer_state"])
        scheduler.load_state_dict(checkpoint["scheduler_state"])
        if checkpoint.get("scaler_state"):
            scaler.load_state_dict(checkpoint["scaler_state"])
        start_epoch = int(checkpoint["epoch"])
        if history_path.exists():
            with history_path.open(newline="", encoding="utf-8") as stream:
                history = [{key: int(value) if key == "epoch" else float(value) for key, value in row.items()}
                           for row in csv.DictReader(stream)]
        print(f"Resuming final retraining at epoch {start_epoch + 1}/{settings.epochs}", flush=True)
    for epoch in range(start_epoch, settings.epochs):
        metrics = _epoch(model, train_loader, device, settings, optimizer, scaler)
        scheduler.step(); history.append({"epoch": epoch + 1, **metrics})
        print(
            f"[{output_dir}] final epoch {epoch + 1:03d}/{settings.epochs} "
            f"loss={metrics['loss']:.4f} dice={metrics['macro_dice']:.4f}",
            flush=True,
        )
        checkpoint = {
            "model_state": _base_model(model).state_dict(),
            "optimizer_state": optimizer.state_dict(), "scheduler_state": scheduler.state_dict(),
            "scaler_state": scaler.state_dict(), "epoch": epoch + 1, "seed": seed,
            "settings": asdict(settings), "metadata": metadata,
        }
        torch.save(checkpoint, last_path)
        with history_path.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(history[0]))
            writer.writeheader(); writer.writerows(history)
    checkpoint = {"model_state": _base_model(model).state_dict(), "encoder_state": _base_model(model).encoder_state_dict(),
                  "epoch": settings.epochs, "seed": seed, "settings": asdict(settings), "metadata": metadata}
    torch.save(checkpoint, output_dir / "final.pt")
    torch.save({"encoder_state": _base_model(model).encoder_state_dict(), "metadata": metadata}, output_dir / "encoder.pt")
    return checkpoint
