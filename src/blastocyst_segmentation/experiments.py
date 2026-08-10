from __future__ import annotations

import csv
import json
from pathlib import Path

import numpy as np

from .config import load_config
from .data.blastocyst import (
    BlastocystDataset, audit_blastocyst, channel_stats, discover_blastocyst,
    records_for_fold, records_in_manifest,
)
from .data.brats import BratsSliceDataset, build_slice_rows, discover_patients, read_slice_manifest
from .data.manifests import (
    make_group_folds, make_patient_splits, manifest_hash, read_rows,
    select_train_fraction, specimen_group, write_rows,
)
from .models import build_model, parameter_count
from .models.factory import replace_first_input_layer
from .training import TrainingSettings, fit, fit_fixed, seed_everything


def _training_settings(config: dict, epochs=None) -> TrainingSettings:
    values = {key: value for key, value in config["training"].items() if key in TrainingSettings.__annotations__}
    if epochs is not None:
        values["epochs"] = int(epochs)
    return TrainingSettings(**values)


def _loader(dataset, config, shuffle=False):
    import torch
    workers = int(config["training"].get("num_workers", 4))
    loader_options = {}
    if workers > 0:
        loader_options.update(
            persistent_workers=config["training"].get("persistent_workers", True),
            prefetch_factor=config["training"].get("prefetch_factor", 2),
        )
    return torch.utils.data.DataLoader(
        dataset, batch_size=config["training"]["batch_size"], shuffle=shuffle,
        num_workers=workers, pin_memory=torch.cuda.is_available(), **loader_options,
    )


def _parallel(model):
    import torch
    return torch.nn.DataParallel(model) if torch.cuda.device_count() > 1 else model


def prepare_blastocyst_manifest(data_config: str, output: str, folds: int = 5):
    train_records = discover_blastocyst(data_config, splits=("train",))
    test_records = discover_blastocyst(data_config, splits=("val",))
    audit_blastocyst(train_records + test_records)
    held_out_groups = {specimen_group(record["image_id"]) for record in test_records}
    eligible_records = [
        record for record in train_records
        if specimen_group(record["image_id"]) not in held_out_groups
    ]
    excluded = len(train_records) - len(eligible_records)
    if excluded:
        print(
            f"Excluded {excluded} training images whose specimen group occurs in the held-out test set",
            flush=True,
        )
    return write_rows(
        output, make_group_folds([record["image_id"] for record in eligible_records], folds)
    )


def crossvalidate_blastocyst(config_path: str):
    config = load_config(config_path)
    data = config["data"]
    manifest = Path(data["manifest"])
    if not manifest.exists():
        prepare_blastocyst_manifest(data["config"], str(manifest), data.get("folds", 5))
    output = Path(config["output_dir"]); output.mkdir(parents=True, exist_ok=True)
    results_path = output / "fold_results.csv"
    rows = []
    if results_path.exists():
        rows = [
            {key: (int(value) if key in {"fold", "parameters", "best_epoch"} else
                   float(value) if key == "best_macro_dice" else value)
             for key, value in row.items()}
            for row in read_rows(results_path)
        ]
    completed = {(row["model"], int(row["fold"])) for row in rows}
    for model_name in config["model"]["candidates"]:
        for fold in range(data.get("folds", 5)):
            run_dir = output / model_name / f"fold_{fold}"
            if (model_name, fold) in completed and (run_dir / "result.json").exists():
                print(f"Skipping completed {model_name} fold {fold}", flush=True)
                continue
            if (run_dir / "result.json").exists():
                result = json.loads((run_dir / "result.json").read_text(encoding="utf-8"))
                if "parameters" not in result:
                    seed_everything(config["seed"])
                    result["parameters"] = parameter_count(
                        build_model(model_name, 3, 3, pretrained=False)
                    )
                rows.append({"model": model_name, "fold": fold, **result})
                rows.sort(key=lambda row: (
                    config["model"]["candidates"].index(row["model"]), int(row["fold"])
                ))
                _write_csv(results_path, rows)
                completed.add((model_name, fold))
                print(f"Recovered completed {model_name} fold {fold} from result.json", flush=True)
                continue
            print(
                f"Starting {model_name} fold {fold + 1}/{data.get('folds', 5)} "
                f"at {data['image_size']}px, global batch {config['training']['batch_size']}",
                flush=True,
            )
            train_records = records_for_fold(data["config"], str(manifest), fold, False)
            val_records = records_for_fold(data["config"], str(manifest), fold, True)
            mean, std = channel_stats(train_records)
            train = BlastocystDataset(train_records, data["image_size"], training=True, mean=mean, std=std)
            val = BlastocystDataset(val_records, data["image_size"], training=False, mean=mean, std=std)
            seed_everything(config["seed"])
            model = build_model(model_name, 3, 3, pretrained=config["model"].get("pretrained", True))
            params = parameter_count(model)
            result = fit(
                _parallel(model), _loader(train, config, True), _loader(val, config),
                run_dir, _training_settings(config),
                {"dataset": "blastocyst", "model": model_name, "fold": fold,
                 "classes": ["ICM", "TE", "ZP"], "normalization_mean": mean.tolist(),
                 "normalization_std": std.tolist(), "manifest_hash": manifest_hash(manifest)}, config["seed"],
            )
            rows = [row for row in rows if (row["model"], int(row["fold"])) != (model_name, fold)]
            rows.append({"model": model_name, "fold": fold, "parameters": params, **result})
            rows.sort(key=lambda row: (config["model"]["candidates"].index(row["model"]), int(row["fold"])))
            _write_csv(results_path, rows)
    summaries = []
    for name in config["model"]["candidates"]:
        selected = [row for row in rows if row["model"] == name]
        summaries.append({"model": name, "mean_macro_dice": float(np.mean([r["best_macro_dice"] for r in selected])),
                          "std_macro_dice": float(np.std([r["best_macro_dice"] for r in selected])),
                          "parameters": int(selected[0]["parameters"]),
                          "median_best_epoch": int(np.median([r["best_epoch"] for r in selected]))})
    summaries.sort(key=lambda row: -row["mean_macro_dice"])
    best_score = summaries[0]["mean_macro_dice"]
    winner = min((row for row in summaries if best_score - row["mean_macro_dice"] <= 0.002),
                 key=lambda row: row["parameters"])
    _write_csv(output / "leaderboard.csv", summaries)
    (output / "winner.json").write_text(json.dumps(winner, indent=2), encoding="utf-8")
    records = records_in_manifest(data["config"], str(manifest))
    mean, std = channel_stats(records)
    dataset = BlastocystDataset(records, data["image_size"], training=True, mean=mean, std=std)
    seed_everything(config["seed"])
    model = build_model(winner["model"], 3, 3, pretrained=True)
    final_dir = output / "final"
    if not (final_dir / "final.pt").exists():
        fit_fixed(_parallel(model), _loader(dataset, config, True), final_dir,
                  _training_settings(config, winner["median_best_epoch"]),
                  {"dataset": "blastocyst", "model": winner["model"], "selection": winner,
                   "classes": ["ICM", "TE", "ZP"], "normalization_mean": mean.tolist(),
                   "normalization_std": std.tolist(), "manifest_hash": manifest_hash(manifest)}, config["seed"])
    return winner


def evaluate_blastocyst_test(
    config_path: str,
    checkpoint_path: str | None = None,
    model_name: str | None = None,
    output_csv: str | None = None,
):
    """Evaluate the selected final model once on the frozen held-out test set."""
    import torch

    config = load_config(config_path)
    experiment_dir = Path(config["output_dir"])
    winner_path = experiment_dir / "winner.json"
    if not winner_path.exists():
        raise FileNotFoundError(
            f"Missing {winner_path}; complete all cross-validation folds before testing"
        )
    winner = json.loads(winner_path.read_text(encoding="utf-8"))
    selected_model = model_name or winner["model"]
    if selected_model != winner["model"]:
        raise ValueError(
            "The held-out test set may only evaluate the model selected by cross-validation: "
            f"{winner['model']}"
        )
    checkpoint_path = Path(checkpoint_path or experiment_dir / "final" / "final.pt")
    if not checkpoint_path.exists():
        raise FileNotFoundError(f"Missing final checkpoint: {checkpoint_path}")
    checkpoint = torch.load(checkpoint_path, map_location="cpu", weights_only=False)
    metadata = checkpoint.get("metadata", {})
    if metadata.get("model") != selected_model or metadata.get("dataset") != "blastocyst":
        raise ValueError("Checkpoint metadata does not match the selected blastocyst model")

    test_records = discover_blastocyst(config["data"]["config"], splits=("val",))
    if not test_records:
        raise FileNotFoundError("The frozen blastocyst test partition is empty")
    audit_blastocyst(test_records)
    mean = np.asarray(metadata["normalization_mean"], dtype=np.float32)
    std = np.asarray(metadata["normalization_std"], dtype=np.float32)
    dataset = BlastocystDataset(
        test_records, config["data"]["image_size"], training=False, mean=mean, std=std
    )
    loader = _loader(dataset, config)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = build_model(selected_model, 3, 3, pretrained=False)
    model.load_state_dict(checkpoint["model_state"])
    model.to(device).eval()

    names = ("ICM", "TE", "ZP")
    intersection = np.zeros(3, dtype=np.float64)
    pred_pixels = np.zeros(3, dtype=np.float64)
    target_pixels = np.zeros(3, dtype=np.float64)
    rows = []
    with torch.inference_mode():
        for batch in loader:
            prediction = torch.sigmoid(model(batch["image"].to(device))) >= 0.5
            target = batch["mask"].to(device).bool()
            batch_intersection = (prediction & target).sum((2, 3)).cpu().numpy()
            batch_prediction = prediction.sum((2, 3)).cpu().numpy()
            batch_target = target.sum((2, 3)).cpu().numpy()
            intersection += batch_intersection.sum(axis=0)
            pred_pixels += batch_prediction.sum(axis=0)
            target_pixels += batch_target.sum(axis=0)
            for index, image_id in enumerate(batch["id"]):
                denominator = batch_prediction[index] + batch_target[index]
                union = batch_prediction[index] + batch_target[index] - batch_intersection[index]
                dice = np.divide(
                    2 * batch_intersection[index], denominator,
                    out=np.ones(3, dtype=float), where=denominator > 0,
                )
                iou = np.divide(
                    batch_intersection[index], union,
                    out=np.ones(3, dtype=float), where=union > 0,
                )
                row = {"image_id": image_id}
                row.update({f"dice_{name}": float(dice[i]) for i, name in enumerate(names)})
                row.update({f"iou_{name}": float(iou[i]) for i, name in enumerate(names)})
                row["macro_dice"] = float(dice.mean())
                row["macro_iou"] = float(iou.mean())
                rows.append(row)

    denominator = pred_pixels + target_pixels
    union = pred_pixels + target_pixels - intersection
    dice = np.divide(2 * intersection, denominator, out=np.ones(3), where=denominator > 0)
    iou = np.divide(intersection, union, out=np.ones(3), where=union > 0)
    output_csv = Path(output_csv or experiment_dir / "test" / "per_image_metrics.csv")
    _write_csv(output_csv, rows)
    summary = {
        "model": selected_model,
        "checkpoint": str(checkpoint_path),
        "test_images": len(rows),
        **{f"dice_{name}": float(dice[i]) for i, name in enumerate(names)},
        **{f"iou_{name}": float(iou[i]) for i, name in enumerate(names)},
        "macro_dice": float(dice.mean()),
        "macro_iou": float(iou.mean()),
        "mean_per_image_macro_dice": float(np.mean([row["macro_dice"] for row in rows])),
        "mean_per_image_macro_iou": float(np.mean([row["macro_iou"] for row in rows])),
    }
    summary_path = output_csv.with_name("summary.json")
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def prepare_brats(config_path: str, slice_output: str):
    config = load_config(config_path)
    patients = discover_patients(config["root"], tuple(config["modalities"]))
    if not patients:
        raise FileNotFoundError(f"No complete BraTS patients found below {config['root']}")
    slices, strata = build_slice_rows(patients)
    split_rows = make_patient_splits([row["patient_id"] for row in patients], strata, config.get("split_seed", 42))
    write_rows(config["split_manifest"], split_rows)
    split_by_patient = {row["patient_id"]: row["split"] for row in split_rows}
    for row in slices:
        row["split"] = split_by_patient[row["patient_id"]]
    write_rows(slice_output, slices)
    return {"patients": len(patients), "slices": len(slices)}


def _balanced_training_slices(rows, patient_ids, seed):
    eligible = [row for row in rows if row["patient_id"] in patient_ids]
    positive = [row for row in eligible if int(row["has_tumor"])]
    negative = [row for row in eligible if not int(row["has_tumor"]) and int(row.get("has_brain", 1))]
    rng = np.random.default_rng(seed)
    if len(negative) > len(positive):
        negative = [negative[index] for index in rng.choice(len(negative), len(positive), replace=False)]
    return positive + negative


def _initialize_target_model(name, initialization, encoder_path):
    import torch
    if initialization == "imagenet":
        return build_model(name, 4, 3, pretrained=True)
    model = build_model(name, 3 if initialization == "blastocyst" else 4, 3, pretrained=False)
    if initialization == "blastocyst":
        checkpoint = torch.load(encoder_path, map_location="cpu", weights_only=False)
        model.load_encoder_state_dict(checkpoint["encoder_state"])
        replace_first_input_layer(model, 4)
    return model


def run_brats_transfer(config_path: str, slice_manifest: str, winner_path: str, encoder_path: str):
    import torch
    from .evaluation import evaluate_brats_volumes
    config = load_config(config_path); data_config = load_config(config["data"]["config"])
    winner = json.loads(Path(winner_path).read_text(encoding="utf-8"))
    model_name = winner["model"] if config["model"]["name"] == "auto" else config["model"]["name"]
    patients = discover_patients(data_config["root"], tuple(data_config["modalities"]))
    slices, splits = read_slice_manifest(slice_manifest), read_rows(data_config["split_manifest"])
    output = Path(config["output_dir"]); pending = []
    val_rows = [row for row in slices if row["split"] == "val"]
    test_rows = [row for row in slices if row["split"] == "test"]
    for fraction in config["data"]["train_fractions"]:
        patient_ids = select_train_fraction(splits, float(fraction))
        for initialization in config["initializations"]:
            for seed in config["seeds"]:
                seed_everything(seed)
                train_rows = _balanced_training_slices(slices, patient_ids, seed)
                train = BratsSliceDataset(patients, train_rows, data_config["image_size"], True)
                val = BratsSliceDataset(patients, val_rows, data_config["image_size"], False)
                run_dir = output / f"fraction_{float(fraction):.2f}" / initialization / f"seed_{seed}"
                model = _initialize_target_model(model_name, initialization, encoder_path)
                parallel_model = _parallel(model)
                def validation_metric(candidate, validation=val, destination=run_dir / "validation_patient_metrics.csv"):
                    rows = evaluate_brats_volumes(candidate, _loader(validation, config), destination)
                    return np.mean([row["macro_dice"] for row in rows])
                result = fit(parallel_model, _loader(train, config, True), _loader(val, config), run_dir,
                             _training_settings(config), {"dataset": "brats2021", "model": model_name,
                             "initialization": initialization, "fraction": fraction,
                             "classes": ["WT", "TC", "ET"], "modalities": ["t1", "t1ce", "t2", "flair"],
                             "split_hash": manifest_hash(data_config["split_manifest"])}, seed,
                             validation_metric_fn=validation_metric)
                pending.append({"run_dir": run_dir, "fraction": fraction,
                                "initialization": initialization, "seed": seed, **result})
    # Test data is not opened until every training run and checkpoint decision is complete.
    results = []
    test = BratsSliceDataset(patients, test_rows, data_config["image_size"], False)
    for run in pending:
        model = _initialize_target_model(model_name, run["initialization"], encoder_path)
        checkpoint = torch.load(run["run_dir"] / "best.pt", map_location="cpu", weights_only=False)
        model.load_state_dict(checkpoint["model_state"])
        model.to(torch.device("cuda" if torch.cuda.is_available() else "cpu"))
        patient_metrics = evaluate_brats_volumes(
            model, _loader(test, config), run["run_dir"] / "test_patient_metrics.csv"
        )
        result = {key: value for key, value in run.items() if key != "run_dir"}
        result["test_macro_dice"] = float(np.mean([row["macro_dice"] for row in patient_metrics]))
        results.append(result); _write_csv(output / "study_results.csv", results)
    return results


def evaluate_brats_checkpoint(data_config_path, slice_manifest, checkpoint_path, model_name, output_csv, split="test"):
    import torch
    from .evaluation import evaluate_brats_volumes
    data_config = load_config(data_config_path)
    patients = discover_patients(data_config["root"], tuple(data_config["modalities"]))
    rows = [row for row in read_slice_manifest(slice_manifest) if row["split"] == split]
    dataset = BratsSliceDataset(patients, rows, data_config["image_size"], False)
    model = build_model(model_name, 4, 3, pretrained=False)
    checkpoint = torch.load(checkpoint_path, map_location="cpu", weights_only=False)
    model.load_state_dict(checkpoint["model_state"])
    model.to(torch.device("cuda" if torch.cuda.is_available() else "cpu"))
    evaluation_config = {"training": {"batch_size": 12, "num_workers": 4}}
    return evaluate_brats_volumes(model, _loader(dataset, evaluation_config), output_csv)


def summarize_transfer(study_results_path: str, output_path: str):
    from .evaluation import paired_bootstrap_interval
    study_root = Path(study_results_path).parent
    rows = read_rows(study_results_path)
    groups = {}
    for row in rows:
        key = (float(row["fraction"]), row["initialization"])
        groups.setdefault(key, []).append(float(row["test_macro_dice"]))
    summary = [
        {"fraction": fraction, "initialization": initialization, "runs": len(values),
         "mean_test_macro_dice": float(np.mean(values)), "std_test_macro_dice": float(np.std(values))}
        for (fraction, initialization), values in sorted(groups.items())
    ]
    _write_csv(output_path, summary)
    comparisons = []
    for fraction in sorted({float(row["fraction"]) for row in rows}):
        per_condition = {}
        for initialization in ("blastocyst", "imagenet", "random"):
            patient_values = {}
            relevant = [row for row in rows if float(row["fraction"]) == fraction and row["initialization"] == initialization]
            for row in relevant:
                path = study_root / f"fraction_{fraction:.2f}" / initialization / f"seed_{row['seed']}" / "test_patient_metrics.csv"
                for patient in read_rows(path):
                    patient_values.setdefault(patient["patient_id"], []).append(float(patient["macro_dice"]))
            per_condition[initialization] = {key: float(np.mean(value)) for key, value in patient_values.items()}
        for control in ("imagenet", "random"):
            patient_ids = sorted(set(per_condition["blastocyst"]) & set(per_condition[control]))
            estimate, lower, upper = paired_bootstrap_interval(
                np.asarray([per_condition["blastocyst"][item] for item in patient_ids]),
                np.asarray([per_condition[control][item] for item in patient_ids]),
            )
            comparisons.append({"fraction": fraction, "comparison": f"blastocyst_minus_{control}",
                                "patients": len(patient_ids), "mean_difference": estimate,
                                "ci95_lower": lower, "ci95_upper": upper})
    _write_csv(Path(output_path).with_name("transfer_comparisons.csv"), comparisons)
    return summary


def _write_csv(path: str | Path, rows: list[dict]):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader(); writer.writerows(rows)
