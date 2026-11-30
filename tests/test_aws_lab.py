"""Offline tests for the account foundation scripts."""
from contextlib import ExitStack
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

import boto3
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
    names = ("sts", "s3", "kms", "budgets", "iam", "bedrock", "resourcegroupstaggingapi")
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
