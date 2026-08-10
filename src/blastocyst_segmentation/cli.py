from __future__ import annotations

import argparse
import json

from .experiments import (
    crossvalidate_blastocyst,
    evaluate_blastocyst_test,
    evaluate_brats_checkpoint,
    prepare_blastocyst_manifest,
    prepare_brats,
    run_brats_transfer,
    summarize_transfer,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="blastocyst-seg", description="Blastocyst-to-BraTS transfer experiments")
    commands = parser.add_subparsers(dest="command", required=True)

    manifest = commands.add_parser("prepare-blastocyst", help="Create grouped cross-validation folds")
    manifest.add_argument("--config", default="configs/blastocyst_data.yaml")
    manifest.add_argument("--output", default="manifests/blastocyst_folds.csv")
    manifest.add_argument("--folds", type=int, default=5)

    crossval = commands.add_parser("crossval-blastocyst", help="Benchmark candidates and retrain the winner")
    crossval.add_argument("--config", default="configs/blastocyst_experiment.yaml")

    blastocyst_test = commands.add_parser(
        "evaluate-blastocyst-test", help="Evaluate the selected final model on the frozen test set"
    )
    blastocyst_test.add_argument("--config", default="configs/blastocyst_experiment.yaml")
    blastocyst_test.add_argument("--checkpoint")
    blastocyst_test.add_argument("--model")
    blastocyst_test.add_argument("--output")

    brats = commands.add_parser("prepare-brats", help="Audit BraTS and create patient/slice manifests")
    brats.add_argument("--config", default="configs/brats2021_data.yaml")
    brats.add_argument("--slice-output", default="manifests/brats2021_slices.csv")

    transfer = commands.add_parser("train-brats", help="Run the controlled 27-run transfer study")
    transfer.add_argument("--config", default="configs/brats_transfer.yaml")
    transfer.add_argument("--slices", default="manifests/brats2021_slices.csv")
    transfer.add_argument("--winner", default="artifacts/experiments/blastocyst_train_only/winner.json")
    transfer.add_argument("--encoder", default="artifacts/experiments/blastocyst_train_only/final/encoder.pt")

    evaluate = commands.add_parser("evaluate", help="Evaluate one BraTS checkpoint on a frozen split")
    evaluate.add_argument("--data-config", default="configs/brats2021_data.yaml")
    evaluate.add_argument("--slices", default="manifests/brats2021_slices.csv")
    evaluate.add_argument("--checkpoint", required=True)
    evaluate.add_argument("--model", required=True)
    evaluate.add_argument("--split", choices=("val", "test"), default="test")
    evaluate.add_argument("--output", default="artifacts/evaluation/test_patient_metrics.csv")

    summary = commands.add_parser("summarize-experiments", help="Aggregate transfer-study results")
    summary.add_argument("--results", default="artifacts/experiments/brats/study_results.csv")
    summary.add_argument("--output", default="artifacts/experiments/brats/summary.csv")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "prepare-blastocyst":
        result = prepare_blastocyst_manifest(args.config, args.output, args.folds)
    elif args.command == "crossval-blastocyst":
        result = crossvalidate_blastocyst(args.config)
    elif args.command == "evaluate-blastocyst-test":
        result = evaluate_blastocyst_test(
            args.config, args.checkpoint, args.model, args.output
        )
    elif args.command == "prepare-brats":
        result = prepare_brats(args.config, args.slice_output)
    elif args.command == "train-brats":
        result = run_brats_transfer(args.config, args.slices, args.winner, args.encoder)
    elif args.command == "evaluate":
        result = evaluate_brats_checkpoint(args.data_config, args.slices, args.checkpoint,
                                           args.model, args.output, args.split)
    elif args.command == "summarize-experiments":
        result = summarize_transfer(args.results, args.output)
    else:  # pragma: no cover
        raise AssertionError(args.command)
    print(json.dumps(result if isinstance(result, (dict, list)) else {"output": str(result)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
