# Blastocyst Semantic Segmentation

This project segments three structures in human blastocyst microscopy images: the inner cell mass (ICM), the trophectoderm (TE) and the zona pellucida (ZP). It covers leakage-safe training and model selection, and deployment of the selected model on AWS SageMaker with confidence-based human review.

**Full write-up:** [Project report](docs/project-report.md) · [AWS AIF-C01 lab guide](docs/aws-aif-c01-lab-guide.md)

## Results

Three architectures were each trained on five folds grouped by specimen, using 172 development images:

| Model | CV macro Dice | ICM | TE | ZP |
|---|---:|---:|---:|---:|
| **SegFormer-B2 (selected)** | **0.8936 ± 0.0053** | 0.908 | 0.862 | 0.910 |
| U-Net/ResNet-34 | 0.8900 ± 0.0089 | 0.908 | 0.860 | 0.902 |
| DeepLabV3+/ResNet-50 | 0.8888 ± 0.0059 | 0.902 | 0.859 | 0.905 |

After selection, the 5-fold SegFormer-B2 ensemble scored a macro Dice of **0.905** on the 63 frozen held-out images. The difference from U-Net on the same images is within the noise. See the [report](docs/project-report.md#results) for confidence intervals and paired comparisons.

## AWS deployment

The selected model runs on a SageMaker Serverless endpoint (CPU, 3 GB). Each request returns masks at the original image size, an overlay, morphology metrics and a confidence score. Images whose confidence falls below a threshold fitted on out-of-fold predictions (τ = 0.8225) are flagged for human review.

| Measurement | Value |
|---|---|
| Masks from the endpoint vs the local model | Dice 1.000 for ICM, TE and ZP |
| Latency | 35.5 s cold start, 2.8–3.0 s warm |
| Development images flagged for review | 12.2% |

Account setup, data upload, packaging, deployment, registry and teardown are scripted with boto3 and unit-tested offline with `botocore` Stubber. The generative-AI layers of the lab (Bedrock, Knowledge Base, Guardrails, A2I) are planned; the [status table](docs/project-report.md#status-and-limitations) shows what is built and what is blocked.

## Repository layout

```text
configs/                         Experiment and AWS lab configuration (source of truth for paths and names)
manifests/                       Leakage-safe fold definitions
src/blastocyst_segmentation/     Data, models, training, evaluation, serving and CLI
scripts/                         Training and evaluation launchers; scripts/aws/ for the lab
deploy/aws/iam/                  IAM trust and policy templates
notebooks/                       EDA and held-out model comparison
tests/                           pytest suite (AWS calls stubbed, no live access)
docs/                            Project report, lab guide and architecture diagram
plans/                           Phase plans, decisions and review reports
```

Datasets (`data/`), checkpoints and experiment outputs (`artifacts/`) are not committed.

## Quick start

```bash
python -m pip install -e '.[train,test,aws]'   # use a CUDA build of PyTorch for training
pytest -m "not slow"
```

### Data audit and grouped folds

```bash
jupyter nbconvert --to notebook --execute --inplace notebooks/01_blastocyst_eda.ipynb
blastocyst-seg prepare-blastocyst
```

The 186 nominal training images include 14 that share a filename-derived specimen group with the 63 held-out images. These are excluded automatically, leaving 172 development images. Masks are loaded as three independent binary channels because they can overlap.

### Benchmark and final model

```bash
blastocyst-seg crossval-blastocyst --config configs/blastocyst_experiment.yaml   # 256 px profile
bash scripts/train_blastocyst_2x3090.sh                                          # 384 px, two RTX 3090
```

The two-GPU profile trains all three candidates on five folds, selects the winner by macro Dice, and retrains it on all development images to produce `final/final.pt`. A tie rule picks the model with the fewest parameters when scores are within 0.002 Dice. Training resumes after an interruption. If CUDA runs out of memory, lower `batch_size` and choose a new `output_dir` rather than mixing runs.

### Held-out evaluation

Run this only after cross-validation and retraining are complete:

```bash
bash scripts/evaluate_blastocyst_test.sh
```

The script refuses to open the test set until all fold results, the leaderboard and the final checkpoint exist. `notebooks/02_evaluate_three_models_on_val.ipynb` compares the 5-fold ensembles of all three architectures on the held-out set, with paired bootstrap intervals. Neither result may be used to change the cross-validation winner.

### AWS lab

```bash
python scripts/aws/calibrate_confidence.py   # fit tau on out-of-fold predictions
python scripts/aws/package_model.py          # build model.tar.gz
python scripts/aws/teardown.py --all         # preview; add --yes to delete
```

Resources are created by following the runbooks in the [lab guide](docs/aws-aif-c01-lab-guide.md).

## BraTS 2021 transfer study

A second pipeline tests whether blastocyst-pretrained encoders transfer to brain-tumour MRI segmentation. Place each patient in `data/brats2021/<patient-id>/` as `<patient-id>_{t1,t1ce,t2,flair,seg}.nii.gz`, then run:

```bash
blastocyst-seg prepare-brats --config configs/brats2021_data.yaml
blastocyst-seg train-brats --config configs/brats_transfer.yaml
blastocyst-seg summarize-experiments
```

Labels become overlapping whole-tumour, tumour-core and enhancing-tumour channels, and all four modalities are used. The study compares blastocyst, ImageNet-only and random initialization at 25%, 50% and 100% of the training patients, with three seeds each. Test volumes stay unopened until all 27 checkpoints are selected.

## Reproducibility

Each checkpoint records the model state, seed, training settings, split hash and optimizer, scheduler and scaler state. The YAML files in `configs/` define paths and budgets; edit them, not the code, for smaller smoke runs.

This project is for research and education. It is not intended for clinical use.
