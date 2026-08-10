#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_DIR"

export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-0}"
export PYTHONUNBUFFERED=1
export TOKENIZERS_PARALLELISM=false

if command -v blastocyst-seg >/dev/null 2>&1; then
  SEG_CMD=(blastocyst-seg)
else
  export PYTHONPATH="$PROJECT_DIR/src${PYTHONPATH:+:$PYTHONPATH}"
  SEG_CMD=(python -m blastocyst_segmentation)
fi

python - <<'PY'
import csv
from pathlib import Path

output = Path("artifacts/experiments/blastocyst_train_only_2x3090")
results = output / "fold_results.csv"
if not results.exists():
    raise SystemExit("No fold results found. Run scripts/train_blastocyst_2x3090.sh first.")
rows = list(csv.DictReader(results.open(encoding="utf-8")))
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
if completed != expected:
    raise SystemExit(
        "Refusing to open the held-out test set before all 15 folds finish. "
        f"Missing: {sorted(expected - completed)}"
    )
for required in (output / "winner.json", output / "final" / "final.pt"):
    if not required.exists():
        raise SystemExit(f"Refusing test evaluation; missing artifact: {required}")
PY

"${SEG_CMD[@]}" evaluate-blastocyst-test \
  --config configs/blastocyst_experiment_2x3090.yaml \
  --output artifacts/experiments/blastocyst_train_only_2x3090/test/per_image_metrics.csv
