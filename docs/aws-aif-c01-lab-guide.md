# AWS AI Practitioner lab guide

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

TBD

## L2

TBD

## L3

TBD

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
