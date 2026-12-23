# Blastocyst Semantic Segmentation and AWS Deployment: Project Report

This project trains a model that segments three structures in human blastocyst microscopy images: the inner cell mass (ICM), the trophectoderm (TE) and the zona pellucida (ZP). The selected SegFormer-B2 model reaches a cross-validated macro Dice of **0.894 ± 0.005**. It is deployed as a **SageMaker Serverless endpoint** that returns masks, morphology metrics and a calibrated confidence score, which flags uncertain images for human review. The deployment is part of a hands-on lab for the AWS Certified AI Practitioner (AIF-C01) exam.

The work is for research and education. The model is not validated for clinical embryo selection.

## Contents

- [Highlights](#highlights)
- [Problem and data](#problem-and-data)
- [Method](#method)
- [Results](#results)
- [AWS deployment](#aws-deployment)
- [Engineering practices](#engineering-practices)
- [Status and limitations](#status-and-limitations)
- [Reproducing the work](#reproducing-the-work)
- [Technology](#technology)

## Highlights

- **Leakage-safe evaluation.** Folds are grouped by specimen. Fourteen training images that share a specimen with the held-out set are excluded automatically, which leaves 172 development images.
- **Three-architecture benchmark.** U-Net/ResNet-34, DeepLabV3+/ResNet-50 and SegFormer-B2 were each trained on five grouped folds. The winner was chosen by a tie rule fixed before training.
- **Deployed inference.** One self-contained `model.tar.gz` runs on a CPU serverless endpoint. Masks from the endpoint match the local model exactly (Dice 1.000 per class).
- **Calibrated human review.** The review threshold τ = 0.8225 was fitted on out-of-fold predictions, never on the test set. It flags 12.2% of development images.
- **Tested cloud scripts.** All AWS scripts are unit-tested with `botocore.stub.Stubber`, without live calls. A tag-scoped teardown script previews deletions before it removes anything. The fast suite has 69 tests and all pass.

## Problem and data

Embryologists grade blastocysts partly by the size and quality of the ICM and TE and by the shape of the zona. Pixel masks of these structures support measurements such as class area, ICM/(ICM+TE) ratio and layer thickness.

| Item | Value |
|---|---|
| Images | 186 nominal training images and 63 frozen held-out images (grayscale microscopy, about 450×351 px) |
| Labels | One binary mask each for ICM, TE and ZP; masks can overlap |
| Development set | 172 images, after excluding 14 that share a filename-derived specimen group with the held-out set |
| Folds | Five folds grouped by specimen (`manifests/blastocyst_folds.csv`, hash `b50538810f823dd5`) |

Because the masks overlap, the target is three independent sigmoid channels rather than one multiclass label map.

## Method

**Preprocessing.** Each image is resized so its longest side is 384 px, keeping the aspect ratio, then zero-padded to a square. Masks use nearest-neighbour interpolation so that no intermediate label values appear. Augmentations, applied only during training, transform the image and its masks together.

**Training.** These settings come from `configs/blastocyst_experiment_2x3090.yaml` and ran on two RTX 3090 GPUs:

| Setting | Value |
|---|---|
| Loss | 0.5 × soft Dice + 0.5 × binary cross-entropy |
| Optimizer | AdamW, learning rate 6e-4, weight decay 1e-4, cosine annealing |
| Batch and input | Global batch 24 (12 per GPU), 384×384, mixed precision |
| Stopping | Up to 200 epochs, early stopping with patience 30 on validation macro Dice |
| Initialization | ImageNet-pretrained encoders |

**Model selection.** The selection metric was mean validation macro Dice over the five folds. Among the models within 0.002 Dice of the best score, the one with the fewest parameters wins. The winner was then retrained on all 172 development images for its median best epoch (62), producing `final.pt`.

## Results

### Cross-validation (model selection)

| Rank | Model | Macro Dice | Std | Parameters | Median best epoch |
|---:|---|---:|---:|---:|---:|
| 1 | **SegFormer-B2** | **0.8936** | 0.0053 | 27.3 M | 62 |
| 2 | U-Net/ResNet-34 | 0.8900 | 0.0089 | 24.4 M | 84 |
| 3 | DeepLabV3+/ResNet-50 | 0.8888 | 0.0059 | 26.7 M | 91 |

Per-class Dice of the winner was ICM 0.908, TE 0.862 and ZP 0.910. TE, the thin outer cell layer, was the hardest class for every model. SegFormer-B2 beat DeepLabV3+ on all five paired folds and U-Net on four of five. Its lead over U-Net (0.0036) passes the tie rule, but it is too small to claim that the architecture is generally better.

### Held-out test (post-hoc comparison)

After selection was final, the five fold checkpoints of each architecture were combined into an equal-weight ensemble and evaluated once on the 63 held-out images (`notebooks/02_evaluate_three_models_on_val.ipynb`).

| Ensemble | ICM | TE | ZP | Macro Dice | Per-image macro Dice, 95% CI |
|---|---:|---:|---:|---:|---|
| U-Net/ResNet-34 | 0.930 | 0.884 | 0.910 | 0.908 | 0.893–0.911 |
| **SegFormer-B2** | 0.926 | 0.875 | 0.915 | 0.905 | 0.890–0.909 |
| DeepLabV3+/ResNet-50 | 0.920 | 0.878 | 0.911 | 0.903 | 0.888–0.906 |

The paired bootstrap difference between SegFormer-B2 and U-Net was −0.0025 (95% CI −0.0058 to 0.0008), so the two are statistically indistinguishable on held-out data. The analysis was not used to change the winner. The deployed `final.pt` was not evaluated separately on the held-out set.

### Confidence and human review

Confidence is defined as 1 − ambiguity, where ambiguity is the share of foreground pixels with probability between 0.3 and 0.7. An image goes to review when confidence is below τ or a class is empty. τ was fitted on out-of-fold predictions, so each image was scored by a model that never saw it. The threshold that sends 10–15% of images to review while catching the lowest-Dice cases is τ = 0.8225. At that threshold, 21 of 172 images (12.2%) are flagged, and the out-of-fold macro Dice is 0.887.

## AWS deployment

![EmbryoLens Lite target architecture](architecture/embryolens-aws-architecture.drawio.png)

The diagram shows the target architecture of the lab, *EmbryoLens Lite*. The SageMaker path is built and was run in a real AWS account. The generative-AI and human-review layers are designed but not built yet; see [Status and limitations](#status-and-limitations). Step-by-step runbooks and exam questions are in the [lab guide](aws-aif-c01-lab-guide.md).

### Implemented

| Area | What was built | Evidence |
|---|---|---|
| Account security | Customer-managed KMS key with rotation; S3 bucket with all public access blocked and SSE-KMS default encryption; least-privilege SageMaker execution role rendered from a template; monthly 15 USD budget with 50/80/100% alerts | `scripts/aws/verify_account.py` runs read-only checks and reports PASS, WARN or FAIL |
| Data upload | Disjoint batch and sample sets drawn only from development folds; masks and held-out images are never uploaded | `scripts/aws/upload_dataset.py`, dry run by default |
| Model package | `model.tar.gz` (~100 MB) with weights, SegFormer config, serving settings and a handler, so the endpoint never contacts the Hugging Face Hub | `scripts/aws/package_model.py`, `src/blastocyst_segmentation/serving/` |
| Serverless endpoint | Hugging Face PyTorch CPU container, 3 GB memory, max concurrency 2. The response contains PNG masks at the original size, an overlay, pixel metrics and the confidence block | Cold start 35.5 s, warm 2.8–3.0 s, parity Dice 1.000 for ICM, TE and ZP |
| Batch scoring | 20 images scored through the endpoint, results written to S3 with SSE-KMS | 4 of 20 flagged for review; mean latency 4.4 s including one cold start |
| Model Registry | Unversioned model package `embryolens-segformer-v1` recording the image and artifact location | Status `Completed` |
| Teardown | One script per lab: it discovers resources by name and tag, previews them, and deletes them in dependency order only with `--yes` | `scripts/aws/teardown.py --lab L0/L2/L3` or `--all` |

### Design decisions

- **Serverless rather than a real-time instance:** a request is about 0.5 MB, well within the 4 MB serverless limit, and the endpoint costs nothing while idle.
- **CPU rather than GPU:** inference on one image takes a few seconds on CPU, and no GPU instance is needed for lab-scale traffic.
- **Endpoint draws the overlay:** the planned Lambda orchestrator then needs only `boto3` and the standard library, so no Lambda layer is needed.
- **S3 Vectors for the planned Knowledge Base:** OpenSearch Serverless has a minimum OCU charge that would exceed the budget.

## Engineering practices

- **Evaluation discipline.** Held-out evaluation is guarded: `scripts/evaluate_blastocyst_test.sh` refuses to run until all 15 fold results, the leaderboard and the final checkpoint exist. The calibration step and the AWS upload never read the held-out set.
- **Reproducibility.** Each checkpoint stores the seed, training settings, split hash and optimizer, scheduler and scaler state. Training resumes from the last completed fold or epoch.
- **Configuration as source of truth.** Paths, resource names, budgets and the review threshold live in YAML (`configs/`), not in code. Account IDs and credentials are never stored in the repository.
- **Offline cloud tests.** Every AWS call in the scripts is covered by `botocore.stub.Stubber` tests, including pagination, missing resources and deletion order. Mutation checks confirmed that the deletion-order tests fail when the order is broken.
- **Reviewed changes.** Each phase was implemented in an isolated git worktree and reviewed independently before integration. The plans in `plans/` record acceptance criteria, decisions and results. Commit and branch names follow Conventional Commits, enforced by git hooks.

## Status and limitations

| Lab | Topic | Status |
|---|---|---|
| L0 | Account foundation | Done |
| L1 | ML lifecycle and data upload | Done |
| L2 | Inference package, serverless endpoint, batch scoring | Done. Batch Transform covered by a dry run only, because the instance quota request was declined |
| L3 | Model Registry and Model Card | Partly done. The unversioned package is registered. AWS declined the account quotas for model package groups and model cards, which blocks versioned approval and the Model Card; its content is prepared in the lab guide |
| L4–L6a | Bedrock report generation, Knowledge Base, Guardrails | Not started. Bedrock model calls were blocked at the account level (`Operation not allowed`) as of 2026-12-02 |
| L6b–L8 | A2I human review and orchestrator, security and governance, build vs buy | Not started |

Limitations of the model:

- **Single data source.** All images come from one public dataset, so performance on other microscopes, clinics or populations is unknown.
- **Small dataset.** 172 development images give wide confidence intervals, and the architectures differ by less than the noise.
- **Proxy confidence.** The ambiguity score is a heuristic. On held-out data it was checked only indirectly, through the batch run's review rate.
- **Not for clinical use.** The model has not been validated for clinical decisions, and the morphology metrics are not grading scores.

## Reproducing the work

Install the package with the training, test and AWS extras, then run the fast test suite:

```bash
python -m pip install -e '.[train,test,aws]'
pytest -m "not slow"
```

Prepare the leakage-safe folds and run the benchmark. The two-GPU profile resumes automatically after an interruption. If CUDA runs out of memory, lower only `batch_size` and choose a new `output_dir`.

```bash
blastocyst-seg prepare-blastocyst
bash scripts/train_blastocyst_2x3090.sh
```

After training finishes, build the deployment archive:

```bash
python scripts/aws/calibrate_confidence.py   # fits tau on out-of-fold predictions
python scripts/aws/package_model.py          # writes artifacts/aws_lab/model.tar.gz
```

Follow the [lab guide](aws-aif-c01-lab-guide.md) to create the AWS resources, invoke the endpoint and tear everything down. The README also describes a BraTS 2021 transfer study: the pipeline is implemented, but this report does not cover its results.

## Technology

| Area | Tools |
|---|---|
| Modelling | Python 3.10, PyTorch, Hugging Face Transformers (SegFormer), segmentation-models-pytorch, NumPy, scikit-learn |
| Evaluation | Grouped k-fold cross-validation, Dice and IoU, paired bootstrap confidence intervals |
| AWS | SageMaker (Serverless Inference, Model Registry, Batch Transform), S3, KMS, IAM, AWS Budgets, Service Quotas, boto3, AWS CLI |
| Engineering | pytest with botocore Stubber, git worktrees, Conventional Commits with git hooks, YAML configuration |
