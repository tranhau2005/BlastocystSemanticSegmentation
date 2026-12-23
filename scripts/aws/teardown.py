"""Discover lab resources and optionally delete the phase-one foundation."""
import argparse

from botocore.exceptions import ClientError

from common import load_lab_config, make_client, wait_until

FOUNDATION_LABS = (None, "L0")  # --all and the L0 foundation own these resources.
SAGEMAKER_LABS = (None, "L2")  # --all and L2 own the serverless endpoint resources.
REGISTRY_LABS = (None, "L3")  # --all and L3 own the registry resources.
ENDPOINT_DELETE_TIMEOUT_S = 600
ENDPOINT_DELETE_POLL_S = 10


def _missing(exc, codes):
    return exc.response.get("Error", {}).get("Code") in codes


def discover(config, clients, account, lab=None):
    """Find resources owned by the selected lab; never cross lab boundaries."""
    found = {"bucket": None, "key": None, "role": None, "budget": None}
    if lab in SAGEMAKER_LABS:
        found.update(discover_sagemaker(config, clients))
    if lab in REGISTRY_LABS:
        found.update(discover_registry(config, clients))
    if lab not in FOUNDATION_LABS:
        return found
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


def discover_sagemaker(config, clients):
    """Find the named L2 endpoint, endpoint config and model."""
    checks = (("endpoint", "describe_endpoint", "EndpointName", "endpoint_name"),
              ("endpoint_config", "describe_endpoint_config", "EndpointConfigName", "endpoint_config_name"),
              ("model", "describe_model", "ModelName", "model_name"))
    found = {resource: None for resource, _, _, _ in checks}
    for resource, operation, parameter, config_key in checks:
        name = config["sagemaker"][config_key]
        try:
            getattr(clients["sagemaker"], operation)(**{parameter: name})
            found[resource] = name
        except ClientError as exc:
            error = exc.response.get("Error", {})
            if error.get("Code") != "ValidationException" or "Could not find" not in error.get("Message", ""):
                raise
    return found


def discover_registry(config, clients):
    """Find the named model card, package group, versions and standalone package."""
    checks = (("model_card", "describe_model_card", "ModelCardName", "model_card_name"),
              ("model_package_group", "describe_model_package_group", "ModelPackageGroupName", "model_package_group_name"),
              ("model_package", "describe_model_package", "ModelPackageName", "model_package_name"))
    found = {resource: None for resource, _, _, _ in checks}
    found["model_package_versions"] = None
    client = clients["sagemaker"]
    for resource, operation, parameter, config_key in checks:
        name = config["sagemaker"][config_key]
        try:
            getattr(client, operation)(**{parameter: name})
        except ClientError as exc:
            error = exc.response.get("Error", {})
            message = error.get("Message", "")
            if (error.get("Code") != "ResourceNotFound" and
                    not (error.get("Code") == "ValidationException" and
                         ("does not exist" in message or "Could not find" in message))):
                raise
        else:
            found[resource] = name
            if resource == "model_package_group":
                versions = []
                params = {"ModelPackageGroupName": name}
                while True:
                    page = client.list_model_packages(**params)
                    versions.extend(item["ModelPackageArn"] for item in page.get("ModelPackageSummaryList", []))
                    token = page.get("NextToken")
                    if not token:
                        break
                    params["NextToken"] = token
                found["model_package_versions"] = versions or None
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


def endpoint_gone(clients, name):
    """Report whether SageMaker has finished removing the named endpoint."""
    try:
        clients["sagemaker"].describe_endpoint(EndpointName=name)
    except ClientError as exc:
        error = exc.response.get("Error", {})
        if error.get("Code") == "ValidationException" and "Could not find" in error.get("Message", ""):
            return True
        raise
    return False


def delete_endpoint(clients, account, name, timeout_s=ENDPOINT_DELETE_TIMEOUT_S,
                    interval_s=ENDPOINT_DELETE_POLL_S):
    """Delete an endpoint and wait for it to disappear before later deletes."""
    clients["sagemaker"].delete_endpoint(EndpointName=name)
    if not wait_until(lambda: endpoint_gone(clients, name), timeout_s, interval_s):
        raise RuntimeError(f"Endpoint {name} still exists after {timeout_s}s; "
                           "remaining resources were not deleted")


def delete_endpoint_config(clients, account, name):
    clients["sagemaker"].delete_endpoint_config(EndpointConfigName=name)


def delete_model(clients, account, name):
    clients["sagemaker"].delete_model(ModelName=name)


def delete_model_card(clients, account, name):
    clients["sagemaker"].delete_model_card(ModelCardName=name)


def delete_model_package_versions(clients, account, arns):
    for arn in arns:
        clients["sagemaker"].delete_model_package(ModelPackageName=arn)


def delete_model_package_group(clients, account, name):
    clients["sagemaker"].delete_model_package_group(ModelPackageGroupName=name)


def delete_model_package(clients, account, name):
    clients["sagemaker"].delete_model_package(ModelPackageName=name)


# Extend this registry when later labs add resource types; order matters.
DELETERS = [("endpoint", delete_endpoint), ("endpoint_config", delete_endpoint_config),
            ("model", delete_model), ("model_card", delete_model_card),
            ("model_package_versions", delete_model_package_versions),
            ("model_package_group", delete_model_package_group), ("model_package", delete_model_package),
            ("bucket", delete_bucket), ("budget", delete_budget),
            ("role", delete_role), ("key", schedule_key_deletion)]


def teardown(config, lab=None, yes=False, schedule_kms_deletion=False, session=None):
    clients = {name: make_client(name, config, session) for name in
               ("sts", "resourcegroupstaggingapi", "s3", "kms", "iam", "budgets", "sagemaker")}
    account = clients["sts"].get_caller_identity()["Account"]
    found = discover(config, clients, account, lab)
    for resource, deleter in DELETERS:
        if lab not in REGISTRY_LABS and resource in ("model_card", "model_package_versions",
                                                     "model_package_group", "model_package"):
            continue
        value = found.get(resource)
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
    selection.add_argument("--lab", choices=["L0", "L2", "L3"])
    selection.add_argument("--all", action="store_true")
    parser.add_argument("--config")
    parser.add_argument("--yes", action="store_true", help="Delete discovered resources")
    parser.add_argument("--schedule-kms-deletion", action="store_true", help="Also schedule KMS deletion (requires --yes)")
    args = parser.parse_args(argv)
    teardown(load_lab_config(args.config), lab=args.lab, yes=args.yes, schedule_kms_deletion=args.schedule_kms_deletion)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
