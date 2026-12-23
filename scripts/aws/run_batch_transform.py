"""Preview or run the L2 Batch Transform job against the batch images."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json

from common import load_lab_config, make_client, standard_tags, wait_until

QUOTA_ID = "L-236AE59F"
QUOTA_SERVICE = "sagemaker"
TERMINAL_STATES = {"Completed", "Failed", "Stopped"}


def batch_job_name(when: datetime | None = None) -> str:
    """Build the UTC-stamped transform job name."""
    when = when or datetime.now(timezone.utc)
    return f"embryolens-lite-batch-{when.strftime('%Y%m%d-%H%M%S')}"


def build_request(config: dict, job_name: str) -> dict:
    """Return the complete create_transform_job request."""
    bucket = config["bucket"]
    prefix = config["prefixes"]["batch"].rstrip("/")
    return {
        "TransformJobName": job_name,
        "ModelName": config["sagemaker"]["model_name"],
        "MaxPayloadInMB": 6,
        "TransformInput": {
            "DataSource": {"S3DataSource": {"S3DataType": "S3Prefix",
                                            "S3Uri": f"s3://{bucket}/{prefix}/input/"}},
            "ContentType": "image/bmp",
            "SplitType": "None",
        },
        "TransformOutput": {
            "S3OutputPath": f"s3://{bucket}/{prefix}/output/",
            "Accept": "application/json",
            "AssembleWith": "None",
            "KmsKeyId": config["kms_key_alias"],
        },
        "TransformResources": {
            "InstanceType": config["sagemaker"]["transform_instance_type"],
            "InstanceCount": 1,
        },
        "Tags": standard_tags(config, "L2"),
    }


def transform_quota(client) -> float:
    """Read the current ml.m5.large transform-job quota."""
    quota = client.get_service_quota(ServiceCode=QUOTA_SERVICE, QuotaCode=QUOTA_ID)["Quota"]
    return float(quota["Value"])


def wait_for_job(client, job_name: str, timeout_s: int = 900, interval_s: int = 30) -> str:
    """Poll until the transform job reaches a terminal state and print the result."""
    last = {}

    def done() -> bool:
        nonlocal last
        last = client.describe_transform_job(TransformJobName=job_name)
        return last.get("TransformJobStatus") in TERMINAL_STATES

    if not wait_until(done, timeout_s, interval_s):
        print(f"Transform job {job_name} did not finish within {timeout_s}s")
    status = last.get("TransformJobStatus", "UNKNOWN")
    print(f"Final status: {status}")
    print(f"Failure reason: {last.get('FailureReason') or 'none'}")
    return status


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config")
    parser.add_argument("--yes", action="store_true", help="Create the transform job")
    parser.add_argument("--wait", action="store_true", help="Poll until the job reaches a terminal state")
    args = parser.parse_args(argv)
    config = load_lab_config(args.config)
    job_name = batch_job_name()
    request = build_request(config, job_name)
    print(json.dumps(request, indent=2))
    if not args.yes:
        print(f"Dry run: no transform job created (quota {QUOTA_ID} is checked with --yes)")
        return 0
    quota = transform_quota(make_client("service-quotas", config))
    if quota < 1:
        print(f"Transform quota {QUOTA_ID} is {quota:g}; need at least 1. No job was created.")
        return 2
    sagemaker = make_client("sagemaker", config)
    sagemaker.create_transform_job(**request)
    print(f"Created transform job {job_name}")
    if args.wait:
        wait_for_job(sagemaker, job_name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
