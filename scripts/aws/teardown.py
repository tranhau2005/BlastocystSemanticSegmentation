"""Discover lab resources and optionally delete the phase-one foundation."""
import argparse

from botocore.exceptions import ClientError

from common import load_lab_config, make_client


def _missing(exc, codes):
    return exc.response.get("Error", {}).get("Code") in codes


def discover(config, clients, account, lab=None):
    """Find tagged resources and the named IAM role and budget."""
    filters = [{"Key": "project", "Values": [config["project"]]}]
    if lab:
        filters.append({"Key": "lab", "Values": [lab]})
    arns = set()
    token = None
    while True:
        params = {"TagFilters": filters}
        if token:
            params["PaginationToken"] = token
        page = clients["resourcegroupstaggingapi"].get_resources(**params)
        arns.update(item["ResourceARN"] for item in page.get("ResourceTagMappingList", []))
        token = page.get("PaginationToken")
        if not token:
            break
    found = {"bucket": None, "key": None, "role": None, "budget": None}
    bucket = config["bucket"]
    if "CHANGE-ME" not in bucket and f"arn:aws:s3:::{bucket}" in arns:
        found["bucket"] = bucket
    try:
        metadata = clients["kms"].describe_key(KeyId=config["kms_key_alias"])["KeyMetadata"]
        if metadata["Arn"] in arns and metadata.get("KeyManager") == "CUSTOMER":
            found["key"] = metadata["Arn"]
    except ClientError as exc:
        if not _missing(exc, {"NotFoundException"}):
            raise
    try:
        clients["iam"].get_role(RoleName=config["execution_role_name"])
        found["role"] = config["execution_role_name"]
    except ClientError as exc:
        if not _missing(exc, {"NoSuchEntity", "NoSuchEntityException"}):
            raise
    try:
        clients["budgets"].describe_budget(AccountId=account, BudgetName=config["budget"]["name"])
        found["budget"] = config["budget"]["name"]
    except ClientError as exc:
        if not _missing(exc, {"NotFoundException"}):
            raise
    return found


def delete_bucket(clients, account, name):
    s3 = clients["s3"]
    params = {"Bucket": name, "ExpectedBucketOwner": account}
    while True:
        page = s3.list_object_versions(**params)
        objects = [{"Key": item["Key"], "VersionId": item["VersionId"]}
                   for key in ("Versions", "DeleteMarkers") for item in page.get(key, [])]
        if not objects:
            if page.get("IsTruncated"):
                raise RuntimeError("Truncated version listing returned no objects")
            break
        response = s3.delete_objects(**params, Delete={"Objects": objects, "Quiet": True})
        if response.get("Errors"):
            raise RuntimeError("Unable to delete all bucket object versions")
    # Repeat from the beginning because deleting entries changes pagination.
    while True:
        page = s3.list_multipart_uploads(**params)
        uploads = page.get("Uploads", [])
        if not uploads:
            if page.get("IsTruncated"):
                raise RuntimeError("Truncated multipart listing returned no uploads")
            break
        for upload in uploads:
            s3.abort_multipart_upload(**params, Key=upload["Key"], UploadId=upload["UploadId"])
    s3.delete_bucket(**params)


def delete_budget(clients, account, name):
    clients["budgets"].delete_budget(AccountId=account, BudgetName=name)


def delete_role(clients, account, name):
    iam = clients["iam"]
    attached = [policy["PolicyArn"] for page in iam.get_paginator("list_attached_role_policies").paginate(RoleName=name)
                for policy in page.get("AttachedPolicies", [])]
    inline = [policy for page in iam.get_paginator("list_role_policies").paginate(RoleName=name)
              for policy in page.get("PolicyNames", [])]
    profiles = [profile["InstanceProfileName"] for page in iam.get_paginator("list_instance_profiles_for_role").paginate(RoleName=name)
                for profile in page.get("InstanceProfiles", [])]
    for arn in attached:
        iam.detach_role_policy(RoleName=name, PolicyArn=arn)
    for policy in inline:
        iam.delete_role_policy(RoleName=name, PolicyName=policy)
    for profile in profiles:
        iam.remove_role_from_instance_profile(InstanceProfileName=profile, RoleName=name)
    iam.delete_role(RoleName=name)


def schedule_key_deletion(clients, account, key):
    clients["kms"].schedule_key_deletion(KeyId=key, PendingWindowInDays=7)


# Extend this registry when later labs add resource types; order matters.
DELETERS = [("bucket", delete_bucket), ("budget", delete_budget), ("role", delete_role), ("key", schedule_key_deletion)]


def teardown(config, lab=None, yes=False, schedule_kms_deletion=False, session=None):
    clients = {name: make_client(name, config, session) for name in
               ("sts", "resourcegroupstaggingapi", "s3", "kms", "iam", "budgets")}
    account = clients["sts"].get_caller_identity()["Account"]
    found = discover(config, clients, account, lab)
    for resource, deleter in DELETERS:
        value = found[resource]
        if value is None:
            print(f"{resource}: not found or not tagged for selection")
            continue
        enabled = yes and (resource != "key" or schedule_kms_deletion)
        if enabled:
            action = "SCHEDULE deletion (7 days)" if resource == "key" else "DELETE"
        elif not yes:
            action = "WOULD DELETE (dry-run)" if resource != "key" else "WOULD SCHEDULE deletion (needs --schedule-kms-deletion)"
        else:
            action = "KEEP (needs --schedule-kms-deletion)"
        print(f"{resource}: {value} — {action}")
        if enabled:
            deleter(clients, account, value)
    return found


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--lab", choices=["L0"])
    selection.add_argument("--all", action="store_true")
    parser.add_argument("--config")
    parser.add_argument("--yes", action="store_true", help="Delete discovered resources")
    parser.add_argument("--schedule-kms-deletion", action="store_true", help="Also schedule KMS deletion (requires --yes)")
    args = parser.parse_args(argv)
    teardown(load_lab_config(args.config), lab=args.lab, yes=args.yes, schedule_kms_deletion=args.schedule_kms_deletion)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
