#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_DIR"

export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-0,1}"
export PYTHONUNBUFFERED=1
export TOKENIZERS_PARALLELISM=false
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-8}"

if command -v blastocyst-seg >/dev/null 2>&1; then
  SEG_CMD=(blastocyst-seg)
else
  export PYTHONPATH="$PROJECT_DIR/src${PYTHONPATH:+:$PYTHONPATH}"
  SEG_CMD=(python -m blastocyst_segmentation)
fi

python - <<'PY'
import torch

count = torch.cuda.device_count()
print(f"PyTorch {torch.__version__}; CUDA devices visible: {count}")
for index in range(count):
    properties = torch.cuda.get_device_properties(index)
    print(f"  GPU {index}: {properties.name}, {properties.total_memory / 1024**3:.1f} GiB")
if count < 2:
    raise SystemExit("Two CUDA GPUs are required. Check CUDA_VISIBLE_DEVICES and the NVIDIA driver.")
PY

OUTPUT_DIR="artifacts/experiments/blastocyst_train_only_2x3090"
mkdir -p "$OUTPUT_DIR"

"${SEG_CMD[@]}" prepare-blastocyst \
  --config configs/blastocyst_data.yaml \
  --output manifests/blastocyst_folds.csv

"${SEG_CMD[@]}" crossval-blastocyst \
  --config configs/blastocyst_experiment_2x3090.yaml \
  2>&1 | tee -a "$OUTPUT_DIR/training.log"

python - <<'PY'
import csv
from pathlib import Path

output = Path("artifacts/experiments/blastocyst_train_only_2x3090")
rows = list(csv.DictReader((output / "fold_results.csv").open(encoding="utf-8")))
completed = {
    (row["model"], int(row["fold"]))
    for row in rows
    if (output / row["model"] / f"fold_{row['fold']}" / "result.json").exists()
}
expected = {
    (model, fold)
    for model in ("unet_resnet34", "deeplabv3plus_resnet50", "segformer_b2")
    for fold in range(5)
}
missing = sorted(expected - completed)
if missing:
    raise SystemExit(f"Training is not complete; missing folds: {missing}")
for required in (output / "leaderboard.csv", output / "winner.json", output / "final" / "final.pt"):
    if not required.exists():
        raise SystemExit(f"Training is not complete; missing artifact: {required}")
print("Training complete: 15/15 folds and selected-model final retraining finished.")
PY
