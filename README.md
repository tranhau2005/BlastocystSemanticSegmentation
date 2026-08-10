# Blastocyst Semantic Segmentation

This repository is organized for semantic segmentation of three blastocyst
structures: inner cell mass (ICM), trophectoderm (TE), and zona pellucida (ZP).
The primary target is a three-channel multi-label mask because the source masks
can overlap. Historical YOLO experiments are retained as a baseline.

## Repository layout

```text
configs/                         Dataset configuration
data/blastocyst/semantic/        Original-resolution images and binary masks
data/blastocyst/yolo/            Legacy 224x224 images and YOLO polygons
data/blastocyst/excluded/        Images excluded from the current split
notebooks/                       Reproducible analysis notebooks
src/blastocyst_segmentation/     Data, model, training, evaluation, and experiment package
tests/                           Automated tests
legacy/                          Historical scripts and notebooks
artifacts/legacy/                Historical weights, runs, plots, and metrics
```

The semantic split contains 186 nominal training images and 63 frozen test
images (stored in the historical `val` directories). Fourteen nominal training
images share a filename-derived specimen group with the test partition and are
automatically excluded to prevent specimen leakage. Therefore, 172 development
images enter grouped cross-validation, early stopping, model selection, and
normalization-statistic estimation. Each image has one binary mask for each
class. Mask files retain their original resolution and must be loaded as
independent channels rather than collapsed by class priority.

## Exploratory data analysis

Install the analysis dependencies and execute the notebook from the repository
root:

```bash
python -m pip install -r requirements.txt
jupyter nbconvert --to notebook --execute --inplace notebooks/01_blastocyst_eda.ipynb
```

The notebook validates image/mask/YOLO pairing, image properties, class coverage,
mask overlap, polygon labels, and possible specimen leakage between splits. The
existing split is intentionally preserved; suspected related samples are reported
for review before model training.

## Installation

Use a CUDA-compatible PyTorch build for the training machine, then install the
package and training dependencies:

```bash
python -m pip install -e '.[train,test]'
```

Dataset auditing, split generation, metrics, and their tests can run with only
the base dependencies. Model imports are lazy and give an actionable error when
the training extras are absent.

## Blastocyst model selection

First confirm the filename-derived specimen grouping against authoritative
metadata. Then generate leakage-safe grouped folds and run the three-model
benchmark:

```bash
blastocyst-seg prepare-blastocyst
blastocyst-seg crossval-blastocyst --config configs/blastocyst_experiment.yaml
```

The benchmark compares U-Net/ResNet-34, DeepLabV3+/ResNet-50, and SegFormer-B2
with five grouped folds. It writes fold checkpoints, a leaderboard, the selected
model description, and an encoder retrained on all blastocyst development data
below `artifacts/experiments/blastocyst_train_only/`.

The primary target is three independent sigmoid channels. Training uses a
BCE/soft-Dice loss; selection uses macro Dice over ICM, TE, and ZP. The legacy
YOLO artifacts are not candidates because they use a different task formulation
and some historical runs did not have a valid held-out validation path.

### Completed 384px benchmark (2026-08-09)

The leakage-safe two-GPU run completed all 15 cross-validation folds. Scores
below are the mean and population standard deviation of the best validation
macro-Dice from five paired specimen-group folds:

| Rank | Model | Macro Dice | Std | Parameters | Median best epoch |
|---:|---|---:|---:|---:|---:|
| 1 | **SegFormer-B2** | **0.8936** | 0.0053 | 27,348,931 | 62 |
| 2 | U-Net/ResNet-34 | 0.8900 | 0.0089 | 24,436,659 | 84 |
| 3 | DeepLabV3+/ResNet-50 | 0.8888 | 0.0059 | 26,678,099 | 91 |

Mean per-class Dice at each fold's selected checkpoint was:

| Model | ICM | TE | ZP |
|---|---:|---:|---:|
| **SegFormer-B2** | **0.9083** | **0.8619** | **0.9104** |
| U-Net/ResNet-34 | 0.9076 | 0.8604 | 0.9019 |
| DeepLabV3+/ResNet-50 | 0.9021 | 0.8590 | 0.9053 |

SegFormer-B2 beat DeepLabV3+ on all five paired folds and U-Net on four of
five. Its mean advantage over U-Net was 0.0036 Dice, so it is the correct winner
under the predeclared 0.002 tie rule, although the small margin should not be
interpreted as strong evidence that the architecture is universally superior.
TE remained the hardest class for every candidate. The mean train-minus-
validation Dice gap at the selected epoch was 0.056 for SegFormer, 0.059 for
U-Net, and 0.067 for DeepLabV3+, indicating moderate overfitting controlled by
checkpoint selection and early stopping.

The selected SegFormer was retrained for 62 epochs on all 172 leakage-safe
development images. Its final training macro-Dice was 0.9412 (ICM 0.9624, TE
0.9186, ZP 0.9426). These training scores are not estimates of test performance.
The final checkpoint is stored at
`artifacts/experiments/blastocyst_train_only_2x3090/final/final.pt`.

Checkpoint metadata and the 172-row fold manifest share hash
`b50538810f823dd5`. At the time of this review, the frozen 63-image test set had
not been evaluated. Full fold results and learning histories are stored below
`artifacts/experiments/blastocyst_train_only_2x3090/`.

### Two RTX 3090 high-capacity profile

For two 24 GB RTX 3090 GPUs, use the dedicated resumable launcher:

```bash
bash scripts/train_blastocyst_2x3090.sh
```

The profile in `configs/blastocyst_experiment_2x3090.yaml` uses 384×384 inputs,
a global batch of 24 (12 per GPU), 200 maximum epochs, patience 30, AMP, TF32,
and 16 persistent loader workers. Results are isolated under
`artifacts/experiments/blastocyst_train_only_2x3090/` so older checkpoints whose
folds included the held-out partition cannot be resumed accidentally. The
complete console stream is appended to `training.log`. The launcher exits
successfully only after all three candidates complete all five folds and the
cross-validation winner is retrained on all 172 leakage-safe development images.

After training has completed, evaluate the selected model once on the 63-image
held-out test set:

```bash
bash scripts/evaluate_blastocyst_test.sh
```

The evaluation launcher refuses to open the test set unless all 15 fold results,
the leaderboard, winner metadata, and final checkpoint exist. It writes
per-image metrics and an aggregate `summary.json` below the experiment's
`test/` directory. Do not use test results to choose between the three models.

Training is resumable. Run the same command again after interruption: completed
folds are skipped, while an incomplete fold restores `last.pt`, optimizer,
scheduler, scaler, epoch history, and early-stopping state. Do not change the
configuration inside an existing output directory; choose a new `output_dir`
when changing image size, batch size, learning rate, or epoch policy.

If CUDA reports out-of-memory, lower only `batch_size` from 24 to 16 and choose a
new output directory such as `blastocyst_2x3090_batch16`; do not mix that run with
the batch-24 leaderboard.

## BraTS 2021 transfer study

Place each patient in `data/brats2021/<patient-id>/` with files named:

```text
<patient-id>_t1.nii.gz
<patient-id>_t1ce.nii.gz
<patient-id>_t2.nii.gz
<patient-id>_flair.nii.gz
<patient-id>_seg.nii.gz
```

Prepare fixed patient-level splits and the axial-slice manifest, then launch the
controlled study:

```bash
blastocyst-seg prepare-brats --config configs/brats2021_data.yaml
blastocyst-seg train-brats --config configs/brats_transfer.yaml
blastocyst-seg summarize-experiments
```

Raw BraTS labels are converted to overlapping whole-tumor (WT), tumor-core (TC),
and enhancing-tumor (ET) channels. All four modalities are used. Pretrained RGB
kernels are expanded to four channels by assigning the mean RGB kernel to the
fourth channel and scaling by `3/4`.

The study compares blastocyst, ImageNet-only, and random initialization at 25%,
50%, and 100% of the patient-level training partition using three seeds. The
validation checkpoint is selected from reconstructed patient-volume macro Dice.
Test volumes remain unopened until all 27 checkpoints have been selected. Final
tables include per-patient Dice, IoU, HD95, aggregate mean/standard deviation,
and paired bootstrap confidence intervals for transfer improvements.

One frozen checkpoint can be evaluated separately with:

```bash
blastocyst-seg evaluate \
  --checkpoint artifacts/experiments/brats/fraction_1.00/blastocyst/seed_42/best.pt \
  --model unet_resnet34
```

## Reproducibility and outputs

Every checkpoint records the model state, seed, training settings, data split
hash, class mapping/provenance metadata, and optimizer/scheduler state. CSV
histories and patient-level metric tables are stored beside checkpoints. The
YAML files in `configs/` are the source of truth for paths and experiment
budgets; reduce workers, batch size, epochs, seeds, or fractions there for a
smoke run.

This pipeline is intended for representation-transfer research, not clinical
use. A positive transfer claim requires the paired 95% confidence interval over
patient macro-Dice to be above zero for at least one data fraction without a
material full-data regression.
