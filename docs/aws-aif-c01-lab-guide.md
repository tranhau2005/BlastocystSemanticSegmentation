#  AWS AI Practitioner lab guide

![EmbryoLens AWS architecture](architecture/embryolens-aws-architecture.drawio.png)

## Contents

- [L0: Account foundation](#l0-account-foundation)
- [L1](#l1)
- [L2](#l2)
- [L3](#l3)
- [L4](#l4)
- [L5](#l5)
- [L6](#l6)
- [L7](#l7)
- [L8](#l8)

## L0: Account foundation

The resources in this lab are created manually. Review [the configuration](../configs/aws_lab.yaml) for the region, names, budget and model IDs. Install the tools from the repository root with `python -m pip install -e '.[aws]'` and install the AWS CLI separately. Do not put account IDs, email addresses, or credentials in the config.

### Console runbook

1. Sign in as the root user, open **Security credentials**, and enable multi-factor authentication (MFA). Reserve the root user for tasks that require it.
2. Open **IAM Identity Center**, enable it if necessary, and create a user named `lab-admin`. Assign that user administrative access to the lab account using an appropriate permission set. Configure the AWS CLI using `aws configure sso`, then sign in with `aws sso login` and select the intended profile. Use that identity for the remaining steps.
   - **Alternative: an IAM user.** Create an IAM user (for example `lab-user`) under **IAM → Users**, attach `AdministratorAccess`, and enable MFA for it. IAM users are global, so the Console region shown at creation time does not matter. Create one access key with the **Command Line Interface (CLI)** use case, then run `aws configure --profile embryolens` in your own terminal, enter the key, and set the default region to `us-east-1`. Select the profile with `export AWS_PROFILE=embryolens`. The access key is a long-lived credential: never paste it into chats, files, or the repository, and deactivate and delete it when the labs finish.
3. In the `us-east-1` region, open **Key Management Service → Customer managed keys → Create key**. Choose a symmetric encryption key, set the alias from `kms_key_alias`, enable automatic rotation, and add tags `project=embryolens-lite` and `lab=L0`. Keep the default key policy: its account-root statement lets IAM policies grant key use, so the execution role's inline policy (step 5) is enough and you do not need to add the role as a key user.
4. Open **S3 → Create bucket** in the configured region. Choose a globally unique name and replace `bucket` in the YAML with that exact name. Enable all four **Block Public Access** settings. Set default encryption to **SSE-KMS**, select the customer managed key created above, and enable **Bucket Key**. Add the tags `project=embryolens-lite` and `lab=L0` in the bucket's Properties.
5. Open **IAM → Roles → Create role**. Choose a custom trust policy and paste [the trust JSON](../deploy/aws/iam/lab-execution-role-trust.json). Set the role name from `execution_role_name` and add `project=embryolens-lite` and `lab=L0` tags. From the repository root run `python scripts/aws/render_iam.py` (or supply `--account-id YOUR_ACCOUNT_ID`), then add its JSON as an inline permissions policy to the role.
6. Open **Billing and Cost Management → Budgets → Create budget**. Create a monthly **Cost budget** with the configured name and a fixed limit of 15 USD. Add percentage-based alerts at 50%, 80%, and 100%, with at least one email subscriber for each. Use your own address in the Console only. Budgets alert but do not stop charges.
7. Open **Amazon Bedrock** in the configured region. Confirm the configured Claude Haiku and Titan Text Embeddings V2 model IDs and their availability and access for your account. Complete any provider access requirements in the Console. Model availability and access can vary by account and region.

### Verify

From the repository root, with the lab account's profile selected (`AWS_PROFILE`):

```bash
python scripts/aws/verify_account.py
```

The command reports PASS, FAIL, or WARN and exits with status 1 if any check fails. A warning for model access or KMS rotation needs review; subscriber addresses are never printed. The verifier uses read-only AWS APIs.

### Exam questions

1. **Shared responsibility:** Who secures the physical AWS data centers? **Answer:** AWS; customers remain responsible for their configuration and data.
2. **Root account:** How should the root account be protected? **Answer:** Enable MFA, safeguard its credentials, and use it only for root-specific tasks.
3. **IAM role and user:** What distinguishes an IAM role from an IAM user? **Answer:** A role is assumed to obtain temporary credentials; an IAM user is a persistent identity.
4. **SSE-S3 and SSE-KMS:** What is the main operational difference? **Answer:** SSE-S3 uses S3-managed encryption keys; SSE-KMS uses KMS keys and supports KMS key policies and audit controls.
5. **Budgets and Cost Explorer:** Which alerts against a threshold and which explores spending? **Answer:** AWS Budgets sends threshold alerts; Cost Explorer analyzes costs and usage over time.

### Teardown

Preview the tagged L0 resources and the named role and budget:

```bash
python scripts/aws/teardown.py --lab L0
# Or select all project-tagged resources supported by this script:
python scripts/aws/teardown.py --all
```

Review the list and account before adding `--yes` to delete the discovered bucket and all its object versions, the named budget, and the named IAM role and its attached/inline policies. KMS keys are retained unless both `--yes` and `--schedule-kms-deletion` are supplied; then the configured, tagged customer managed key is scheduled for deletion after seven days. Scheduled deletion can make encrypted data inaccessible. Deletion is irreversible for the bucket contents and may incur costs until completed.

## L1

### ML lifecycle, this project, and AWS services


| ML lifecycle             | Project activity                                                                                                                         | AWS service example                                |
| ------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------- |
| Collect data             | Blastocyst images are stored locally.                                                                                                    | Amazon S3                                          |
| Label data               | Existing ICM, TE, and ZP masks provide pixel labels.                                                                                     | Amazon SageMaker Ground Truth                      |
| Explore and prepare data | The [EDA notebook](../notebooks/01_blastocyst_eda.ipynb) checks image and mask properties; leakage-safe folds select development images. | Amazon SageMaker Studio notebooks or Data Wrangler |
| Train                    | Three segmentation models were trained locally on grouped development folds.                                                             | Amazon SageMaker Training Jobs                     |
| Evaluate                 | Grouped validation and Dice scores support model selection; the held-out test assesses final performance after selection.                | Amazon SageMaker Processing or Studio notebooks    |
| Deploy                   | The lab uses the locally trained model for inference; training is not repeated on AWS.                                                   | Amazon SageMaker endpoints or Batch Transform      |
| Monitor                  | Review inference behavior and data changes after deployment.                                                                             | Amazon SageMaker Model Monitor                     |


The upload script selects disjoint sets from the development fold manifest only.
From the repository root, preview the default 20 batch images and 5 samples:

```bash
python scripts/aws/upload_dataset.py --n-batch 20 --n-samples 5
```

Review the printed image IDs and keys. Add `--yes` to upload using the configured
bucket and prefixes. The bucket's default encryption applies. The script does not
upload masks or read the held-out image directory.

### Exam questions

1. **Supervised and unsupervised learning:** What distinguishes them? **Answer:** Supervised learning uses labeled examples; unsupervised learning finds structure in unlabeled data.
2. **Semantic and instance segmentation:** How do their outputs differ? **Answer:** Semantic segmentation labels each pixel by class; instance segmentation also distinguishes individual objects of the same class.
3. **Data splits:** Why separate training, validation, and test data? **Answer:** Training fits the model, validation supports model selection, and a held-out test estimates performance after selection; grouping related specimens reduces leakage.
4. **Overfitting:** What does a growing train-versus-validation performance gap suggest? **Answer:** The model may be learning training-specific patterns that do not generalize; early stopping or regularization can help.
5. **Ground Truth:** What is Amazon SageMaker Ground Truth used for? **Answer:** It helps create labeled datasets using human labeling workflows and supported automation.

## L2

### L2a: Package the model

The SageMaker Hugging Face PyTorch container loads `model.tar.gz` from S3, adds `code/` to the Python path and calls `model_fn`, `input_fn`, `predict_fn` and `output_fn` from `code/inference.py`. The archive is self-contained, so the endpoint never downloads weights or configs from the Hugging Face Hub.


| Archive path                    | Purpose                                                                       |
| ------------------------------- | ----------------------------------------------------------------------------- |
| `final.pt`                      | SegFormer-B2 weights retrained on all 172 development images                  |
| `config/config.json`            | SegFormer architecture config (3 labels), loaded with `local_files_only=True` |
| `serving.json`                  | Input size (384) and review threshold `tau`                                   |
| `code/inference.py`             | SageMaker handler entry point                                                 |
| `code/requirements.txt`         | Pinned `transformers==4.57.6` plus numpy, Pillow, scipy, scikit-learn         |
| `code/blastocyst_segmentation/` | Copy of the project package (preprocessing, model wrapper, predictor)         |


The response is JSON with base64 PNG masks for ICM, TE and ZP at the original image size, a base64 overlay PNG, pixel metrics (class areas, ICM/(ICM+TE), mean TE and ZP thickness, equivalent diameter) and a confidence block. Confidence is `1 - max ambiguity`, where ambiguity is the share of foreground pixels with probability between 0.3 and 0.7. `needs_review` is true when confidence is below `tau` or a class is empty.

**Calibrate `tau` (local, GPU).** `tau` is fitted on out-of-fold predictions from the five cross-validation checkpoints, so each image is scored by a model that never saw it and the frozen test set is never opened. The target is to send 10 to 15% of images to human review while catching as many of the worst-Dice images as possible.

```bash
python scripts/aws/calibrate_confidence.py   # writes artifacts/aws_lab/calibration.json and calibration.png
```

Result on 2026-11-30: `tau = 0.8225`, 21 of 172 images (12.2%) flagged, out-of-fold macro Dice 0.887. Copy `tau` into `a2i.tau` in `configs/aws_lab.yaml` before packaging.

**Build the archive (local).**

```bash
python scripts/aws/package_model.py          # writes artifacts/aws_lab/model.tar.gz (~100 MB) and lists its files
```

### Console runbook: upload the archive

1. Open **S3** &gt; **Buckets** &gt; your lab bucket > folder `models/`.
2. Choose **Upload** &gt; **Add files** and select `artifacts/aws_lab/model.tar.gz`.
3. Expand **Properties** &gt; **Server-side encryption**. Keep **Use bucket settings for default encryption** so the object is encrypted with the lab KMS key. Keep the storage class **Standard**.
4. Choose **Upload** and wait for **Upload succeeded**.
5. Open the object and copy its **S3 URI** (`s3://<bucket>/models/model.tar.gz`). You need it in L2b.

Verify (read-only):

```bash
AWS_PROFILE=embryolens aws s3api head-object --bucket <bucket> --key models/model.tar.gz \
  --query '{Size:ContentLength,SSE:ServerSideEncryption,BucketKey:BucketKeyEnabled}'
```

### L2b: Serverless endpoint and batch

A SageMaker deployment has three layers. The **Model** names the container image, the `model.tar.gz` in S3 and the execution role. The **Endpoint configuration** fixes how it runs (serverless memory, concurrency, variants) and cannot be edited. The **Endpoint** is the running HTTPS URL and the only layer that accrues inference cost. To change memory, create a new configuration and point the endpoint at it with **Update endpoint**; the URL stays the same. Tear down in the reverse order: endpoint, configuration, model.

#### Console runbook: deploy

1. Open **SageMaker AI** &gt; **Inference** &gt; **Models** &gt; **Create model**. Use the name `sagemaker.model_name` from the config and the execution role from L0. Choose **Provide model artifacts and inference image location**, paste the `sagemaker.image_uri` (the AWS-owned Hugging Face PyTorch inference image, CPU) and the S3 URI of `models/model.tar.gz`. Add the environment variable `SAGEMAKER_PROGRAM=inference.py` only. Under **Tags** (not environment variables), add `project=embryolens-lite` and `lab=L2`.
2. Open **Endpoint configurations** &gt; **Create endpoint configuration**. Name it `sagemaker.endpoint_config_name`, choose type **Serverless**, add the model as the production variant, and set memory to 3072 MB and max concurrency to 2. Accounts start with a lower serverless memory quota; 4096 MB needs a Service Quotas increase, and the model peaks at about 1.3 GB, so 3072 MB is enough. Add the same tags.
3. Open **Endpoints** &gt; **Create endpoint**. Name it `sagemaker.endpoint_name`, select the existing configuration, add the tags and create it. Wait until the status is **InService** (a few minutes).

Verify (read-only):

```bash
AWS_PROFILE=embryolens aws sagemaker describe-endpoint --endpoint-name embryolens-lite-serverless \
  --query '{Status:EndpointStatus,Config:EndpointConfigName}'
```

#### Invoke and check parity

```bash
python scripts/aws/invoke_endpoint.py --image <development image> --repeat 3 --parity
```

The script sends the image three times (the first call is cold), writes the masks, overlay and metrics to `artifacts/aws_lab/invoke/<image>/`, then runs the same image through the local model from `model.tar.gz` and compares the masks. A 200 response only proves the call succeeded; parity proves the endpoint's preprocessing, transformers version and postprocessing match the local model. The script exits with status 1 if any class Dice is below 0.999.

#### Batch scoring through the endpoint

```bash
python scripts/aws/invoke_endpoint.py --batch          # dry run: lists batch/input/ and the planned outputs
python scripts/aws/invoke_endpoint.py --batch --yes    # invokes the endpoint and writes batch/output/<name>.out
```

Outputs use the same `<input name>.out` naming as Batch Transform, so the later labs read either source.

#### Batch Transform

Batch Transform starts instances for one job over an S3 prefix and stops them when the job ends. New accounts have a quota of 0 for `ml.m5.large for transform job usage`; request 1 in **Service Quotas** &gt; **Amazon SageMaker**. `run_batch_transform.py` prints the request by default and, with `--yes`, checks the quota first and exits with status 2 if it is still 0.

```bash
python scripts/aws/run_batch_transform.py               # dry run
python scripts/aws/run_batch_transform.py --yes --wait  # needs quota >= 1
```

Each image is one record (`SplitType=None`), so no batch strategy is set.

#### Inference options


| Option                 | Fits                                                   | Idle cost                   | Latency                                 | This lab                               |
| ---------------------- | ------------------------------------------------------ | --------------------------- | --------------------------------------- | -------------------------------------- |
| Real-time endpoint     | Steady traffic, strict latency                         | Instance runs 24/7          | Lowest, no cold start                   | Not used: idle cost exceeds the budget |
| Serverless Inference   | Intermittent traffic, payloads up to 4 MB, no GPU      | None                        | Cold start on the first call after idle | Used for interactive calls             |
| Asynchronous Inference | Large payloads (up to 1 GB) or long processing, queued | Can scale to zero           | Minutes, result written to S3           | Not used                               |
| Batch Transform        | Whole datasets offline, no endpoint needed             | None (job-scoped instances) | Job runtime                             | Pending quota approval                 |


Measured on 2026-12-01 (serverless, 3072 MB, CPU):


| Measurement               | Result                                                        |
| ------------------------- | ------------------------------------------------------------- |
| Cold call                 | 35.5 s (single image), 33.9 s (first image of the batch)      |
| Warm call                 | 2.77–2.98 s per image                                         |
| Parity Dice ICM / TE / ZP | 1.000 / 1.000 / 1.000                                         |
| 20-image batch            | 20 outputs, mean 4.44 s per image, 4 of 20 flagged for review |


Serverless is billed per millisecond of processing for the configured memory, so this whole lab run cost a few cents; check **Billing** &gt; **Cost Explorer** filtered by the `project` tag after activating it as a cost allocation tag.

#### L2b exam questions

1. **Cold start:** Why was the first call about ten times slower than the rest? **Answer:** Serverless Inference scales to zero when idle, so the first request waits for capacity, the container image, dependency installation and model loading.
2. **Removing cold starts:** How do you keep serverless latency low after long idle periods? **Answer:** Configure provisioned concurrency, or use a real-time endpoint; both keep warm capacity and cost money while idle.
3. **Offline scoring:** Which option scores a large S3 dataset nightly without a persistent endpoint? **Answer:** Batch Transform.
4. **Large or slow requests:** Which option queues requests with payloads up to 1 GB and returns results through S3? **Answer:** Asynchronous Inference.
5. **Updating an endpoint:** How do you change serverless memory without changing the endpoint URL? **Answer:** Create a new endpoint configuration and update the endpoint to use it; configurations are immutable.

#### Teardown

```bash
python scripts/aws/teardown.py --lab L2          # dry run
python scripts/aws/teardown.py --lab L2 --yes    # deletes endpoint, waits, then configuration and model
```

`--lab L2` touches only the named SageMaker endpoint, configuration and model; the L0 bucket, key, role and budget are deleted only by `--lab L0` or `--all`.

### Exam questions

1. **Inference options:** Which SageMaker inference option fits intermittent traffic with no cost while idle? **Answer:** Serverless Inference; you pay per request duration and memory, and accept cold starts.
2. **Model artifact:** Where does a SageMaker endpoint read model weights from? **Answer:** A `model.tar.gz` in Amazon S3 referenced by the SageMaker Model, unpacked into `/opt/ml/model` in the container.
3. **Confidence threshold:** Why calibrate the review threshold on out-of-fold predictions instead of the test set? **Answer:** Using the test set to choose a threshold leaks information and makes the final evaluation optimistic.
4. **Human review:** Which AWS service routes low-confidence ML predictions to people? **Answer:** Amazon Augmented AI (A2I).
5. **Encryption:** If the bucket default is SSE-KMS, what happens to an object uploaded without encryption settings? **Answer:** S3 encrypts it with the bucket's default KMS key.

## L3

### Model Registry and Model Card

**Model Registry** keeps versions of a model. A **Model Package Group** holds the versions; each version records the inference image, the `model.tar.gz` location and the supported content types, and carries an approval status (`PendingManualApproval`, `Approved`, `Rejected`). Deployment pipelines deploy only `Approved` versions. Tags belong to the group; versions inherit them. An **unversioned model package** (created with `ModelPackageName` and no group) records the same inference specification but has no version number and no approval status. **Model Cards** document intended use, training data, evaluation and risks for governance and transparency.

**Account quotas.** New accounts can start with a quota of 0 for `Maximum number of SageMaker Model Package Groups allowed per account` (L-BC8DC54C, default 250) and `Maximum number of model card versions allowed per account` (L-EF24FBDB, default 100). Check them in **Service Quotas** > **Amazon SageMaker** and request an increase before starting. Both resources are free.

#### Register the model

With the group quota (versioned registry, approval workflow):

```bash
aws sagemaker create-model-package-group --model-package-group-name embryolens-segformer \
  --model-package-group-description "SegFormer-B2 blastocyst ICM/TE/ZP segmentation" \
  --tags Key=project,Value=embryolens-lite Key=lab,Value=L3
aws sagemaker create-model-package --model-package-group-name embryolens-segformer \
  --model-approval-status PendingManualApproval \
  --model-package-description "SegFormer-B2 retrained on 172 dev images; CV macro Dice 0.8936" \
  --inference-specification file://inference-spec.json     # no --tags: versions inherit the group's tags
aws sagemaker update-model-package --model-package-arn <version ARN> \
  --model-approval-status Approved --approval-description "Parity and latency verified in L2b"
```

`inference-spec.json` lists the `sagemaker.image_uri`, `s3://<bucket>/models/model.tar.gz`, `SAGEMAKER_PROGRAM=inference.py`, the image content types and `application/json`.

Without the group quota, register an unversioned package with `--model-package-name embryolens-segformer-v1` instead of the group and status arguments. Tags are allowed on it, but an `Environment` map is not; the Hugging Face container finds `code/inference.py` inside `model.tar.gz` without `SAGEMAKER_PROGRAM`. This lab registered `embryolens-segformer-v1` this way on 2026-12-02 while the quota requests were open.

#### Model Card content

Create the card in **SageMaker AI** > **Governance** > **Model cards** > **Create model card** (needs the card-version quota). Name it `embryolens-segformer-card` (`sagemaker.model_card_name`) and enter:

| Section | Content |
|---|---|
| Model overview | SegFormer-B2 semantic segmentation of human blastocyst images into inner cell mass (ICM), trophectoderm (TE) and zona pellucida (ZP). Input resized to 384 px; output masks at the original size plus pixel metrics. Deployed as `embryolens-lite-serverless`; registered as `embryolens-segformer-v1`. |
| Intended uses | Research and education: measuring ICM, TE and ZP areas and thickness to support embryology study and AWS lab practice. Not intended for clinical embryo selection or any patient decision. Risk rating: high if misused clinically, so human review is required. |
| Training details | 172 development images from a single public blastocyst dataset with expert ICM/TE/ZP masks. Five-fold cross-validation grouped by specimen to prevent leakage, then retraining on all 172 images (`final.pt`). |
| Evaluation | Cross-validation macro Dice 0.8936 ± 0.0053. Out-of-fold macro Dice 0.887. Held-out test (63 images, 5-fold SegFormer ensemble, evaluated once after model selection): Dice ICM 0.926, TE 0.875, ZP 0.915. TE is the hardest class. Endpoint parity Dice 1.000 against the local model. |
| Human review | Confidence = 1 − max class ambiguity. Images with confidence below τ = 0.8225 (fitted on out-of-fold predictions; flags 12.2% of development images) or an empty class go to human review. |
| Ethical considerations | Single-source data may not generalize to other microscopes, clinics or populations. Automation bias: users may over-trust masks. Images are de-identified research data; keep them encrypted (SSE-KMS). |
| Caveats and recommendations | Validate on local data before any new use. Keep a person in the loop for flagged images. Monitor the review rate and input drift; re-calibrate τ when the data source changes. |

#### Teardown

```bash
python scripts/aws/teardown.py --lab L3          # dry run
python scripts/aws/teardown.py --lab L3 --yes    # deletes the model card, group versions, group, then the unversioned package
```

Names come from `configs/aws_lab.yaml` (`sagemaker.model_package_name`, `model_package_group_name`, `model_card_name`); resources that were never created are reported as not found and skipped.

#### L3 exam questions

1. **Model Registry:** What does a Model Package Group store? **Answer:** Versioned model packages, each with its inference specification, metrics and approval status.
2. **Approval workflow:** Which approval status must a version have before a deployment pipeline should deploy it? **Answer:** `Approved`.
3. **Model Cards:** What are SageMaker Model Cards for? **Answer:** Documenting a model's intended use, training data, evaluation results and risks to support governance and transparency.
4. **AI Service Cards:** How do AWS AI Service Cards differ from Model Cards? **Answer:** AWS publishes AI Service Cards for its own AI services; customers write Model Cards for their own models.
5. **Lineage:** Why record the image, artifact location and data behind each version? **Answer:** Lineage makes a deployed model reproducible and auditable.

## L4

TBD

## L5

TBD

## L6

TBD

## L7

TBD

## L8

TBD