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
src/blastocyst_segmentation/     Future training and evaluation package
tests/                           Automated tests
legacy/                          Historical scripts and notebooks
artifacts/legacy/                Historical weights, runs, plots, and metrics
```

The semantic split contains 186 training images and 63 validation images. Each
image has one binary mask for each class. Mask files retain their original
resolution and must be loaded as independent channels rather than collapsed by
class priority.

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

## Next stages

Training code should consume the paths and class order in
`configs/blastocyst_data.yaml`, use sigmoid outputs with one channel per class,
and report per-class Dice/IoU in addition to aggregate scores. A group-aware split
should be considered after the filename-derived specimen identifiers are checked
against authoritative metadata.
