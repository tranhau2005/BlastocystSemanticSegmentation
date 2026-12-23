"""Offline tests for the account foundation scripts."""
from contextlib import ExitStack
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

import boto3
from botocore.exceptions import ClientError
from botocore.stub import Stubber
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "aws"))
import common
import render_iam
import teardown
import verify_account

ACCOUNT = "123456789012"
KEY = "12345678-1234-1234-1234-123456789012"
KEY_ARN = f"arn:aws:kms:us-east-1:{ACCOUNT}:key/{KEY}"
ROLE = "embryolens-lite-execution"
BUDGET = "embryolens-lite-monthly"


@pytest.fixture
def config():
    value = common.load_lab_config()
    value["bucket"] = "embryolens-lite-example"
    return value


@pytest.fixture
def aws(monkeypatch):
    # Explicit fake credentials and a disabled metadata endpoint prevent credential discovery.
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    session = boto3.Session(aws_access_key_id="test", aws_secret_access_key="test", region_name="us-east-1")
    names = ("sts", "s3", "kms", "budgets", "iam", "bedrock", "resourcegroupstaggingapi", "sagemaker")
    clients = {name: session.client(name) for name in names}
    stubs = {name: Stubber(client) for name, client in clients.items()}
    class ClientSession:
        def client(self, service, region_name):
            assert region_name == "us-east-1"
            return clients[service]
    with ExitStack() as stack:
        for stub in stubs.values():
            stack.enter_context(stub)
        yield ClientSession(), stubs
        for stub in stubs.values():
            stub.assert_no_pending_responses()


def identity(stubs):
    stubs["sts"].add_response("get_caller_identity", {"Account": ACCOUNT, "Arn": f"arn:aws:iam::{ACCOUNT}:user/test", "UserId": "test"}, {})


def role_response():
    return {"Role": {"Path": "/", "RoleName": ROLE, "RoleId": "A" * 16,
                     "Arn": f"arn:aws:iam::{ACCOUNT}:role/{ROLE}",
                     "CreateDate": datetime(2024, 1, 1, tzinfo=timezone.utc),
                     "AssumeRolePolicyDocument": json.dumps({"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": "sts:AssumeRole", "Principal": {"Service": ["sagemaker.amazonaws.com", "lambda.amazonaws.com"]}}]})}}


def add_verify_responses(stubs, config, encrypted=True, limit="15", placeholder=False):
    identity(stubs)
    stubs["kms"].add_response("describe_key", {"KeyMetadata": {"KeyId": KEY, "KeyState": "Enabled", "KeyManager": "CUSTOMER"}}, {"KeyId": config["kms_key_alias"]})
    stubs["kms"].add_response("get_key_rotation_status", {"KeyRotationEnabled": True}, {"KeyId": KEY})
    if not placeholder:
        owner = {"Bucket": config["bucket"], "ExpectedBucketOwner": ACCOUNT}
        stubs["s3"].add_response("get_bucket_location", {"LocationConstraint": "us-east-1"}, owner)
        flags = {key: True for key in ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets")}
        stubs["s3"].add_response("get_public_access_block", {"PublicAccessBlockConfiguration": flags}, owner)
        default = {"SSEAlgorithm": "aws:kms", "KMSMasterKeyID": KEY_ARN} if encrypted else {"SSEAlgorithm": "AES256"}
        stubs["s3"].add_response("get_bucket_encryption", {"ServerSideEncryptionConfiguration": {"Rules": [{"ApplyServerSideEncryptionByDefault": default}]}}, owner)
        if encrypted:
            stubs["kms"].add_response("describe_key", {"KeyMetadata": {"KeyId": KEY}}, {"KeyId": KEY_ARN})
        stubs["s3"].add_response("get_bucket_tagging", {"TagSet": [{"Key": "project", "Value": config["project"]}]}, owner)
    budget = {"BudgetName": BUDGET, "TimeUnit": "MONTHLY", "BudgetType": "COST", "BudgetLimit": {"Amount": limit, "Unit": "USD"}}
    params = {"AccountId": ACCOUNT, "BudgetName": BUDGET}
    stubs["budgets"].add_response("describe_budget", {"Budget": budget}, params)
    # The Budgets API omits ThresholdType for PERCENTAGE, its default, so stub both shapes.
    notifications = [{"NotificationType": "ACTUAL", "ComparisonOperator": "GREATER_THAN", "Threshold": float(n), "NotificationState": "OK"} for n in (50, 80)]
    notifications.append({"NotificationType": "ACTUAL", "ComparisonOperator": "GREATER_THAN", "Threshold": 100.0, "ThresholdType": "PERCENTAGE"})
    stubs["budgets"].add_response("describe_notifications_for_budget", {"Notifications": notifications}, params)
    for notification in notifications:
        stubs["budgets"].add_response("describe_subscribers_for_notification", {"Subscribers": [{"SubscriptionType": "EMAIL", "Address": "private@example.invalid"}]}, {**params, "Notification": notification})
    stubs["iam"].add_response("get_role", role_response(), {"RoleName": ROLE})
    models = list(config["bedrock"].values())
    stubs["bedrock"].add_response("list_foundation_models", {"modelSummaries": [{"modelId": model, "modelArn": f"arn:aws:bedrock:us-east-1::foundation-model/{model}"} for model in models]}, {})
    for model in models:
        stubs["bedrock"].add_response("get_foundation_model_availability", {"modelId": model, "agreementAvailability": {"status": "AVAILABLE"}, "authorizationStatus": "AUTHORIZED", "entitlementAvailability": "AVAILABLE", "regionAvailability": "AVAILABLE"}, {"modelId": model})


def test_load_config_and_required_keys(tmp_path, config):
    assert common.load_lab_config()["region"] == "us-east-1"
    del config["budget"]["limit_usd"]
    path = tmp_path / "lab.yaml"
    path.write_text(yaml.safe_dump(config))
    with pytest.raises(ValueError, match=r"budget\.limit_usd"):
        common.load_lab_config(path)


def test_standard_tags(config):
    assert {tag["Key"]: tag["Value"] for tag in common.standard_tags(config, "L0")} == {"project": "embryolens-lite", "lab": "L0"}


@pytest.mark.parametrize("variant,expected", [("pass", None), ("encryption", "Bucket encryption"), ("budget", "Budget"), ("placeholder", "Bucket name")])
def test_verify(aws, config, variant, expected, capsys):
    session, stubs = aws
    if variant == "placeholder":
        config["bucket"] = "embryolens-lite-CHANGE-ME"
    add_verify_responses(stubs, config, encrypted=variant != "encryption", limit="20" if variant == "budget" else "15", placeholder=variant == "placeholder")
    rows = verify_account.verify_account(config, session)
    failures = [name for status, name, _ in rows if status == "FAIL"]
    assert failures == ([] if expected is None else [expected])
    assert "private@example.invalid" not in str(rows) + capsys.readouterr().out


def add_discovery(stubs, config):
    identity(stubs)
    filters = [{"Key": "project", "Values": [config["project"]]}, {"Key": "lab", "Values": ["L0"]}]
    arns = [f"arn:aws:s3:::{config['bucket']}", KEY_ARN]
    stubs["resourcegroupstaggingapi"].add_response("get_resources", {"ResourceTagMappingList": [{"ResourceARN": arn, "Tags": [{"Key": "project", "Value": config["project"]}, {"Key": "lab", "Value": "L0"}]} for arn in arns]}, {"TagFilters": filters})
    stubs["kms"].add_response("describe_key", {"KeyMetadata": {"KeyId": KEY, "Arn": KEY_ARN, "KeyManager": "CUSTOMER"}}, {"KeyId": config["kms_key_alias"]})
    stubs["iam"].add_response("get_role", role_response(), {"RoleName": ROLE})
    stubs["budgets"].add_response("describe_budget", {"Budget": {"BudgetName": BUDGET, "TimeUnit": "MONTHLY", "BudgetType": "COST"}}, {"AccountId": ACCOUNT, "BudgetName": BUDGET})


def test_teardown_dry_run_has_no_deletes(aws, config, capsys):
    session, stubs = aws
    add_discovery(stubs, config)
    found = teardown.teardown(config, lab="L0", session=session)
    assert set(found.values()) == {config["bucket"], KEY_ARN, ROLE, BUDGET}
    output = capsys.readouterr().out
    assert all(value in output for value in found.values())


def test_teardown_yes_without_kms_scheduling(aws, config):
    session, stubs = aws
    add_discovery(stubs, config)
    owner = {"Bucket": config["bucket"], "ExpectedBucketOwner": ACCOUNT}
    versions = [{"Key": "file", "VersionId": "version"}, {"Key": "deleted", "VersionId": "marker"}]
    stubs["s3"].add_response("list_object_versions", {"Versions": [versions[0]], "DeleteMarkers": [versions[1]], "IsTruncated": False}, owner)
    stubs["s3"].add_response("delete_objects", {}, {**owner, "Delete": {"Objects": versions, "Quiet": True}})
    stubs["s3"].add_response("list_object_versions", {"IsTruncated": False}, owner)
    stubs["s3"].add_response("list_multipart_uploads", {"IsTruncated": False}, owner)
    stubs["s3"].add_response("delete_bucket", {}, owner)
    stubs["budgets"].add_response("delete_budget", {}, {"AccountId": ACCOUNT, "BudgetName": BUDGET})
    stubs["iam"].add_response("list_attached_role_policies", {"AttachedPolicies": []}, {"RoleName": ROLE})
    stubs["iam"].add_response("list_role_policies", {"PolicyNames": ["inline"]}, {"RoleName": ROLE})
    stubs["iam"].add_response("list_instance_profiles_for_role", {"InstanceProfiles": []}, {"RoleName": ROLE})
    stubs["iam"].add_response("delete_role_policy", {}, {"RoleName": ROLE, "PolicyName": "inline"})
    stubs["iam"].add_response("delete_role", {}, {"RoleName": ROLE})
    teardown.teardown(config, lab="L0", yes=True, session=session)


def test_render_and_iam_json(config):
    for name in ("lab-execution-role-trust.json", "lab-execution-policy.json"):
        json.loads((ROOT / "deploy" / "aws" / "iam" / name).read_text())
    rendered = json.dumps(render_iam.render_policy(config, ACCOUNT))
    assert "${" not in rendered
    for value in (config["bucket"], config["region"], config["kms_key_alias"], ACCOUNT):
        assert value in rendered


@pytest.mark.parametrize("yes,schedule", [(False, True), (True, True)])
def test_kms_scheduling_requires_both_flags(aws, config, yes, schedule):
    session, stubs = aws
    add_discovery(stubs, config)
    if yes:
        owner = {"Bucket": config["bucket"], "ExpectedBucketOwner": ACCOUNT}
        stubs["s3"].add_response("list_object_versions", {"IsTruncated": False}, owner)
        stubs["s3"].add_response("list_multipart_uploads", {"IsTruncated": False}, owner)
        stubs["s3"].add_response("delete_bucket", {}, owner)
        stubs["budgets"].add_response("delete_budget", {}, {"AccountId": ACCOUNT, "BudgetName": BUDGET})
        stubs["iam"].add_response("list_attached_role_policies", {"AttachedPolicies": []}, {"RoleName": ROLE})
        stubs["iam"].add_response("list_role_policies", {"PolicyNames": []}, {"RoleName": ROLE})
        stubs["iam"].add_response("list_instance_profiles_for_role", {"InstanceProfiles": []}, {"RoleName": ROLE})
        stubs["iam"].add_response("delete_role", {}, {"RoleName": ROLE})
        stubs["kms"].add_response("schedule_key_deletion", {"KeyId": KEY_ARN}, {"KeyId": KEY_ARN, "PendingWindowInDays": 7})
    teardown.teardown(config, lab="L0", yes=yes, schedule_kms_deletion=schedule, session=session)


def test_verify_command_returns_failure_and_hides_subscribers(aws, config, tmp_path, monkeypatch, capsys):
    session, stubs = aws
    config["bucket"] = "embryolens-lite-CHANGE-ME"
    add_verify_responses(stubs, config, placeholder=True)
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(config))
    monkeypatch.setattr(verify_account, "make_client", lambda service, config, session_arg=None: session.client(service, region_name=config["region"]))
    assert verify_account.main(["--config", str(path)]) == 1
    output = capsys.readouterr().out
    assert "FAIL" in output and "private@example.invalid" not in output


SAGEMAKER_CHECKS = (("endpoint", "describe_endpoint", "EndpointName", "endpoint_name"),
                    ("endpoint_config", "describe_endpoint_config", "EndpointConfigName", "endpoint_config_name"),
                    ("model", "describe_model", "ModelName", "model_name"))
CREATED = datetime(2024, 1, 1, tzinfo=timezone.utc)


def add_sagemaker_describes(stubs, config, missing=()):
    """Stub describe calls for the named SageMaker resources."""
    for resource, operation, parameter, config_key in SAGEMAKER_CHECKS:
        name = config["sagemaker"][config_key]
        if resource in missing:
            stubs["sagemaker"].add_client_error(
                operation, service_error_code="ValidationException",
                service_message=f"Could not find {resource}", expected_params={parameter: name})
        else:
            arn = f"arn:aws:sagemaker:us-east-1:{ACCOUNT}:{resource}/{name}"
            if resource == "endpoint":
                response = {"EndpointName": name, "EndpointArn": arn, "EndpointStatus": "InService",
                            "CreationTime": CREATED, "LastModifiedTime": CREATED}
            elif resource == "endpoint_config":
                response = {"EndpointConfigName": name, "EndpointConfigArn": arn,
                            "ProductionVariants": [{"VariantName": "AllTraffic"}], "CreationTime": CREATED}
            else:
                response = {"ModelName": name, "ModelArn": arn, "CreationTime": CREATED}
            stubs["sagemaker"].add_response(operation, response, {parameter: name})


def add_l2_discovery(stubs, config, missing=()):
    """Stub only L2 discovery; foundation APIs must not be called for L2."""
    identity(stubs)
    add_sagemaker_describes(stubs, config, missing)


def forbid_foundation(monkeypatch, session):
    """Fail if any foundation client is touched while tearing down L2."""
    services = ("resourcegroupstaggingapi", "s3", "kms", "iam", "budgets")
    clients = {name: session.client(name, region_name="us-east-1") for name in services}

    class Guarded:
        def __init__(self, service):
            self.service = service

        def __getattr__(self, name):
            raise AssertionError(f"--lab L2 must not use {self.service}.{name}")

    monkeypatch.setattr(teardown, "make_client",
                        lambda service, config, session_arg=None: Guarded(service)
                        if service in services else session.client(service, region_name=config["region"]))


def endpoint_describe(stubs, config, status="Deleting"):
    """Stub a describe_endpoint response while the endpoint is still present."""
    name = config["sagemaker"]["endpoint_name"]
    stubs["sagemaker"].add_response("describe_endpoint", {
        "EndpointName": name,
        "EndpointArn": f"arn:aws:sagemaker:us-east-1:{ACCOUNT}:endpoint/{name}",
        "EndpointStatus": status, "CreationTime": CREATED, "LastModifiedTime": CREATED,
    }, {"EndpointName": name})


def endpoint_missing(stubs, config):
    """Stub the ValidationException returned once the endpoint is gone."""
    name = config["sagemaker"]["endpoint_name"]
    stubs["sagemaker"].add_client_error("describe_endpoint", service_error_code="ValidationException",
                                        service_message=f"Could not find endpoint {name}",
                                        expected_params={"EndpointName": name})


def add_sagemaker_deletes(stubs, config, resources):
    """Stub deletes in the order the teardown registry expects."""
    operations = {"endpoint": ("delete_endpoint", "EndpointName", "endpoint_name"),
                  "endpoint_config": ("delete_endpoint_config", "EndpointConfigName", "endpoint_config_name"),
                  "model": ("delete_model", "ModelName", "model_name")}
    for resource in resources:
        operation, parameter, config_key = operations[resource]
        stubs["sagemaker"].add_response(operation, {}, {parameter: config["sagemaker"][config_key]})


def test_teardown_l2_dry_run_lists_sagemaker_resources(aws, config, monkeypatch, capsys):
    session, stubs = aws
    add_l2_discovery(stubs, config)
    forbid_foundation(monkeypatch, session)
    found = teardown.teardown(config, lab="L2", session=session)
    names = config["sagemaker"]
    assert [found[key] for key in ("endpoint", "endpoint_config", "model")] == [
        names["endpoint_name"], names["endpoint_config_name"], names["model_name"]]
    assert all(found[key] is None for key in ("bucket", "key", "role", "budget"))
    output = capsys.readouterr().out
    assert all(name in output for name in (names["endpoint_name"], names["endpoint_config_name"], names["model_name"]))
    assert "WOULD DELETE (dry-run)" in output


def test_teardown_l2_yes_waits_for_endpoint_then_deletes_config_then_model(aws, config, monkeypatch):
    session, stubs = aws
    add_l2_discovery(stubs, config)
    forbid_foundation(monkeypatch, session)
    add_sagemaker_deletes(stubs, config, ("endpoint",))
    endpoint_describe(stubs, config)
    endpoint_missing(stubs, config)
    add_sagemaker_deletes(stubs, config, ("endpoint_config", "model"))
    polls = []

    def fake_wait_until(predicate, timeout_s, interval_s):
        polls.append((timeout_s, interval_s))
        assert predicate() is False
        assert predicate() is True
        return True

    monkeypatch.setattr(teardown, "wait_until", fake_wait_until)
    teardown.teardown(config, lab="L2", yes=True, session=session)
    assert len(polls) == 1 and polls[0][0] > 0 and polls[0][1] > 0


def test_teardown_l2_skips_missing_sagemaker_resources(aws, config, monkeypatch, capsys):
    session, stubs = aws
    add_l2_discovery(stubs, config, missing=("endpoint",))
    forbid_foundation(monkeypatch, session)
    add_sagemaker_deletes(stubs, config, ("endpoint_config", "model"))
    found = teardown.teardown(config, lab="L2", yes=True, session=session)
    assert found["endpoint"] is None
    output = capsys.readouterr().out
    assert "endpoint: not found" in output
    assert "endpoint_config: " + config["sagemaker"]["endpoint_config_name"] in output


def test_teardown_l2_yes_leaves_foundation_resources_alone(aws, config, monkeypatch, capsys):
    """A real account may have the role/budget/bucket/key; L2 must ignore them."""
    session, stubs = aws
    add_l2_discovery(stubs, config)
    forbid_foundation(monkeypatch, session)
    add_sagemaker_deletes(stubs, config, ("endpoint",))
    endpoint_describe(stubs, config)
    endpoint_missing(stubs, config)
    add_sagemaker_deletes(stubs, config, ("endpoint_config", "model"))
    monkeypatch.setattr(teardown, "wait_until", lambda predicate, timeout_s, interval_s: predicate() or predicate())

    found = teardown.teardown(config, lab="L2", yes=True, session=session)
    assert all(found[key] is None for key in ("bucket", "key", "role", "budget"))
    output = capsys.readouterr().out
    assert "WOULD DELETE" not in output and "KEEP" not in output
    assert sum(" — DELETE" in line for line in output.splitlines()) == 3


def test_teardown_l2_endpoint_wait_timeout_stops_remaining_deletes(aws, config, monkeypatch, capsys):
    session, stubs = aws
    add_l2_discovery(stubs, config)
    forbid_foundation(monkeypatch, session)
    add_sagemaker_deletes(stubs, config, ("endpoint",))
    endpoint_describe(stubs, config)
    monkeypatch.setattr(teardown, "wait_until",
                        lambda predicate, timeout_s, interval_s: predicate() and False)

    with pytest.raises(RuntimeError, match="still exists"):
        teardown.teardown(config, lab="L2", yes=True, session=session)
    output = capsys.readouterr().out
    assert "endpoint_config:" not in output and "model:" not in output


def test_teardown_all_includes_sagemaker_resources(aws, config):
    session, stubs = aws
    identity(stubs)
    filters = [{"Key": "project", "Values": [config["project"]]}]
    stubs["resourcegroupstaggingapi"].add_response("get_resources", {"ResourceTagMappingList": []},
                                                   {"TagFilters": filters})
    stubs["kms"].add_response("describe_key", {"KeyMetadata": {"KeyId": KEY, "Arn": KEY_ARN,
                                                                "KeyManager": "CUSTOMER"}},
                              {"KeyId": config["kms_key_alias"]})
    stubs["iam"].add_response("get_role", role_response(), {"RoleName": ROLE})
    stubs["budgets"].add_response("describe_budget",
                                  {"Budget": {"BudgetName": BUDGET, "TimeUnit": "MONTHLY",
                                              "BudgetType": "COST"}},
                                  {"AccountId": ACCOUNT, "BudgetName": BUDGET})
    add_sagemaker_describes(stubs, config)
    versions = add_registry_describes(stubs, config)
    found = teardown.teardown(config, lab=None, session=session)
    assert found["endpoint"] == config["sagemaker"]["endpoint_name"]
    assert found["model_card"] == config["sagemaker"]["model_card_name"]
    assert found["model_package_group"] == config["sagemaker"]["model_package_group_name"]
    assert found["model_package_versions"] == versions
    assert found["model_package"] == config["sagemaker"]["model_package_name"]


REGISTRY_CHECKS = (
    ("model_card", "describe_model_card", "ModelCardName", "model_card_name"),
    ("model_package_group", "describe_model_package_group", "ModelPackageGroupName", "model_package_group_name"),
    ("model_package", "describe_model_package", "ModelPackageName", "model_package_name"),
)


def add_registry_describes(stubs, config, missing=None, versions=True):
    """Stub registry discovery, including two pages when versions are present."""
    missing = missing or {}
    client = stubs["sagemaker"]
    names = config["sagemaker"]
    group = names["model_package_group_name"]
    arns = [f"arn:aws:sagemaker:us-east-1:{ACCOUNT}:model-package/{group}/{n}" for n in (1, 2)]
    for resource, operation, parameter, config_key in REGISTRY_CHECKS:
        name = names[config_key]
        params = {parameter: name}
        if resource in missing:
            code, message = missing[resource]
            client.add_client_error(operation, service_error_code=code, service_message=message,
                                    expected_params=params)
            continue
        arn = f"arn:aws:sagemaker:us-east-1:{ACCOUNT}:{resource.replace('_', '-')}/{name}"
        if resource == "model_card":
            response = {"ModelCardArn": arn, "ModelCardName": name, "ModelCardVersion": 1,
                        "Content": "{}", "ModelCardStatus": "Draft", "CreationTime": CREATED, "CreatedBy": {}}
        elif resource == "model_package_group":
            response = {"ModelPackageGroupName": name, "ModelPackageGroupArn": arn, "CreationTime": CREATED,
                        "CreatedBy": {}, "ModelPackageGroupStatus": "Completed"}
        else:
            response = {"ModelPackageName": name, "ModelPackageArn": arn, "CreationTime": CREATED,
                        "ModelPackageStatus": "Completed", "ModelPackageStatusDetails": {"ValidationStatuses": []}}
        client.add_response(operation, response, params)
        if resource == "model_package_group":
            if versions:
                for index, package_arn in enumerate(arns):
                    page = {"ModelPackageSummaryList": [{"ModelPackageArn": package_arn,
                              "CreationTime": CREATED, "ModelPackageStatus": "Completed"}]}
                    if index == 0:
                        page["NextToken"] = "next-page"
                    client.add_response("list_model_packages", page,
                                        {"ModelPackageGroupName": name, **({"NextToken": "next-page"} if index else {})})
            else:
                client.add_response("list_model_packages", {"ModelPackageSummaryList": []},
                                    {"ModelPackageGroupName": name})
    return arns if versions and "model_package_group" not in missing else None


def test_teardown_all_yes_deletes_l2_before_registry(aws, config, monkeypatch):
    session, stubs = aws
    identity(stubs)
    add_sagemaker_describes(stubs, config)
    arns = add_registry_describes(stubs, config)
    filters = [{"Key": "project", "Values": [config["project"]]}]
    stubs["resourcegroupstaggingapi"].add_response("get_resources", {"ResourceTagMappingList": []},
                                                   {"TagFilters": filters})
    stubs["kms"].add_client_error("describe_key", service_error_code="NotFoundException",
                                  expected_params={"KeyId": config["kms_key_alias"]})
    stubs["iam"].add_client_error("get_role", service_error_code="NoSuchEntity",
                                  expected_params={"RoleName": config["execution_role_name"]})
    stubs["budgets"].add_client_error("describe_budget", service_error_code="NotFoundException",
                                      expected_params={"AccountId": ACCOUNT, "BudgetName": config["budget"]["name"]})
    add_sagemaker_deletes(stubs, config, ("endpoint",))
    endpoint_describe(stubs, config)
    endpoint_missing(stubs, config)
    add_sagemaker_deletes(stubs, config, ("endpoint_config", "model"))
    names = config["sagemaker"]
    client = stubs["sagemaker"]
    client.add_response("delete_model_card", {}, {"ModelCardName": names["model_card_name"]})
    for arn in arns:
        client.add_response("delete_model_package", {}, {"ModelPackageName": arn})
    client.add_response("delete_model_package_group", {}, {"ModelPackageGroupName": names["model_package_group_name"]})
    client.add_response("delete_model_package", {}, {"ModelPackageName": names["model_package_name"]})
    monkeypatch.setattr(teardown, "wait_until", lambda predicate, timeout_s, interval_s: predicate() or predicate())

    found = teardown.teardown(config, lab=None, yes=True, session=session)
    assert all(found[key] is None for key in ("bucket", "key", "role", "budget"))
    assert found["model_package_versions"] == arns


@pytest.mark.parametrize("yes", [False, True])
def test_teardown_l3_discovers_and_deletes_registry_in_order(aws, config, yes, capsys):
    session, stubs = aws
    identity(stubs)
    arns = add_registry_describes(stubs, config)
    names = config["sagemaker"]
    if yes:
        client = stubs["sagemaker"]
        client.add_response("delete_model_card", {}, {"ModelCardName": names["model_card_name"]})
        for arn in arns:
            client.add_response("delete_model_package", {}, {"ModelPackageName": arn})
        client.add_response("delete_model_package_group", {}, {"ModelPackageGroupName": names["model_package_group_name"]})
        client.add_response("delete_model_package", {}, {"ModelPackageName": names["model_package_name"]})
    found = teardown.teardown(config, lab="L3", yes=yes, session=session)
    expected = {"model_card": names["model_card_name"], "model_package_versions": arns,
                "model_package_group": names["model_package_group_name"], "model_package": names["model_package_name"]}
    assert {key: found[key] for key in expected} == expected
    output = capsys.readouterr().out
    action = "DELETE" if yes else "WOULD DELETE (dry-run)"
    for key, value in expected.items():
        assert f"{key}: {value} — {action}" in output


def test_teardown_l3_skips_missing_resources_without_listing_absent_group(aws, config):
    session, stubs = aws
    identity(stubs)
    missing = {"model_card": ("ResourceNotFound", "missing"),
               "model_package_group": ("ValidationException", "Could not find group"),
               "model_package": ("ValidationException", "ModelPackage arn:example does not exist.")}
    add_registry_describes(stubs, config, missing=missing)
    found = teardown.teardown(config, lab="L3", yes=True, session=session)
    assert all(found[key] is None for key in (*missing, "model_package_versions"))


def test_teardown_l3_empty_group_has_no_versions(aws, config):
    session, stubs = aws
    identity(stubs)
    add_registry_describes(stubs, config, versions=False)
    found = teardown.teardown(config, lab="L3", session=session)
    assert found["model_package_versions"] is None


@pytest.mark.parametrize("resource,code,message", [
    ("model_card", "AccessDeniedException", "denied"),
    ("model_package_group", "ValidationException", "invalid group name"),
    ("model_package", "InternalFailure", "does not exist"),
])
def test_teardown_l3_propagates_unexpected_describe_errors(aws, config, resource, code, message):
    session, stubs = aws
    identity(stubs)
    # Only enqueue calls up to and including the failure.
    names = config["sagemaker"]
    if resource != "model_card":
        name = names["model_card_name"]
        stubs["sagemaker"].add_client_error("describe_model_card", service_error_code="ResourceNotFound",
                                            expected_params={"ModelCardName": name})
    if resource == "model_package":
        name = names["model_package_group_name"]
        stubs["sagemaker"].add_client_error("describe_model_package_group", service_error_code="ResourceNotFound",
                                            expected_params={"ModelPackageGroupName": name})
    _, operation, parameter, config_key = next(check for check in REGISTRY_CHECKS if check[0] == resource)
    stubs["sagemaker"].add_client_error(operation, service_error_code=code, service_message=message,
                                        expected_params={parameter: names[config_key]})
    with pytest.raises(ClientError) as error:
        teardown.teardown(config, lab="L3", session=session)
    assert error.value.response["Error"]["Code"] == code


def test_teardown_cli_accepts_l3(aws, config, monkeypatch, tmp_path):
    session, stubs = aws
    identity(stubs)
    add_registry_describes(stubs, config, versions=False)
    path = tmp_path / "lab.yaml"
    path.write_text(yaml.safe_dump(config))
    monkeypatch.setattr(teardown, "make_client", lambda service, config, session_arg=None:
                        session.client(service, region_name=config["region"]))
    assert teardown.main(["--lab", "L3", "--config", str(path)]) == 0

