"""Verify the manually created AWS lab foundation using read-only APIs."""
import argparse
import json
from urllib.parse import unquote

from botocore.exceptions import BotoCoreError, ClientError

from common import load_lab_config, make_client


def verify_account(config, session=None):
    """Return (status, check, detail) rows; do not print subscriber addresses."""
    rows = []

    def record(ok, name, detail, warning=False):
        rows.append(("PASS" if ok else "WARN" if warning else "FAIL", name, detail))

    def check(name, fn):
        try:
            fn()
        except (ClientError, BotoCoreError, KeyError, ValueError, TypeError) as exc:
            # AWS error messages can contain sensitive values; print only the error code.
            code = exc.response.get("Error", {}).get("Code", "AWS error") if isinstance(exc, ClientError) else type(exc).__name__
            record(False, name, code)

    clients = {name: make_client(name, config, session) for name in
               ("sts", "s3", "kms", "budgets", "iam", "bedrock")}
    account = None
    def identity():
        nonlocal account
        account = clients["sts"].get_caller_identity()["Account"]
        record(True, "Account", "Caller identity retrieved")
    check("Account", identity)

    bucket = config["bucket"]
    valid_bucket = "CHANGE-ME" not in bucket
    record(valid_bucket, "Bucket name", "Configured" if valid_bucket else "Replace CHANGE-ME in config")
    kms = clients["kms"]
    key_id = None
    def key_check():
        nonlocal key_id
        key = kms.describe_key(KeyId=config["kms_key_alias"])["KeyMetadata"]
        key_id = key["KeyId"]
        record(key.get("KeyState") == "Enabled" and key.get("KeyManager") == "CUSTOMER", "KMS key", "Alias resolves to an enabled customer managed key" if key.get("KeyState") == "Enabled" and key.get("KeyManager") == "CUSTOMER" else "Key must be enabled and customer managed")
        rotation = kms.get_key_rotation_status(KeyId=key_id)["KeyRotationEnabled"]
        record(rotation, "KMS rotation", "Enabled" if rotation else "Disabled", warning=True)
    check("KMS key", key_check)

    s3 = clients["s3"]
    if valid_bucket and account:
        owner = {"Bucket": bucket, "ExpectedBucketOwner": account}
        def bucket_exists():
            s3.get_bucket_location(**owner)
            record(True, "Bucket exists", bucket)
        check("Bucket exists", bucket_exists)
        def public_access():
            flags = s3.get_public_access_block(**owner)["PublicAccessBlockConfiguration"]
            ok = all(flags.get(flag) is True for flag in ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets"))
            record(ok, "Bucket public access", "All four blocks enabled" if ok else "All four blocks must be enabled")
        check("Bucket public access", public_access)
        def encryption():
            rules = s3.get_bucket_encryption(**owner)["ServerSideEncryptionConfiguration"]["Rules"]
            defaults = [rule.get("ApplyServerSideEncryptionByDefault", {}) for rule in rules]
            matching = False
            for default in defaults:
                if default.get("SSEAlgorithm") == "aws:kms" and default.get("KMSMasterKeyID") and key_id:
                    actual = kms.describe_key(KeyId=default["KMSMasterKeyID"])["KeyMetadata"]["KeyId"]
                    matching = actual == key_id
                    if matching:
                        break
            record(matching, "Bucket encryption", "Uses configured KMS key" if matching else "Must use configured KMS key")
        check("Bucket encryption", encryption)
        def bucket_tags():
            tags = s3.get_bucket_tagging(**owner)["TagSet"]
            ok = any(t["Key"] == "project" and t["Value"] == config["project"] for t in tags)
            record(ok, "Bucket tag", "Project tag matches config" if ok else "Project tag missing or mismatched")
        check("Bucket tag", bucket_tags)

    if account:
        budgets = clients["budgets"]
        name = config["budget"]["name"]
        def budget_check():
            budget = budgets.describe_budget(AccountId=account, BudgetName=name)["Budget"]
            limit = budget["BudgetLimit"]
            ok = float(limit["Amount"]) == float(config["budget"]["limit_usd"]) and limit["Unit"] == "USD" and budget["BudgetType"] == "COST"
            record(ok, "Budget", "COST budget and USD limit match config" if ok else "Budget type or limit differs from config")
            notifications = []
            token = None
            while True:
                params = {"AccountId": account, "BudgetName": name}
                if token:
                    params["NextToken"] = token
                page = budgets.describe_notifications_for_budget(**params)
                notifications.extend(page["Notifications"])
                token = page.get("NextToken")
                if not token:
                    break
            for threshold in config["budget"]["thresholds_pct"]:
                matching = [n for n in notifications if n.get("ThresholdType", "PERCENTAGE") == "PERCENTAGE" and float(n["Threshold"]) == float(threshold)]
                subscribed = False
                for notification in matching:
                    page_token = None
                    while True:
                        params = {"AccountId": account, "BudgetName": name, "Notification": notification}
                        if page_token:
                            params["NextToken"] = page_token
                        page = budgets.describe_subscribers_for_notification(**params)
                        subscribed |= bool(page.get("Subscribers"))
                        page_token = page.get("NextToken")
                        if not page_token or subscribed:
                            break
                    if subscribed:
                        break
                record(subscribed, f"Budget {threshold}%", "Notification has a subscriber" if subscribed else "Notification or subscriber missing")
        check("Budget", budget_check)

    def role_check():
        role = clients["iam"].get_role(RoleName=config["execution_role_name"])["Role"]
        policy = role["AssumeRolePolicyDocument"]
        if isinstance(policy, str):
            policy = json.loads(unquote(policy))
        services = set()
        for statement in policy.get("Statement", []):
            actions = statement.get("Action", [])
            actions = [actions] if isinstance(actions, str) else actions
            principal = statement.get("Principal", {})
            if statement.get("Effect") != "Allow" or "sts:AssumeRole" not in actions or not isinstance(principal, dict) or statement.get("Condition"):
                continue
            value = principal.get("Service", [])
            services.update([value] if isinstance(value, str) else value)
        ok = {"sagemaker.amazonaws.com", "lambda.amazonaws.com"} <= services
        record(ok, "IAM trust", "SageMaker and Lambda trusted" if ok else "Required service trust missing")
    check("IAM role", role_check)

    bedrock = clients["bedrock"]
    def model_check():
        ids = {item["modelId"] for item in bedrock.list_foundation_models()["modelSummaries"]}
        for model in config["bedrock"].values():
            record(model in ids, "Bedrock model", model)
            if hasattr(bedrock, "get_foundation_model_availability"):
                try:
                    availability = bedrock.get_foundation_model_availability(modelId=model)
                    status = availability.get("authorizationStatus", "UNKNOWN")
                    record(status == "AUTHORIZED", "Bedrock access", f"{model}: {status}", warning=True)
                except (ClientError, BotoCoreError) as exc:
                    code = exc.response.get("Error", {}).get("Code", "AWS error") if isinstance(exc, ClientError) else type(exc).__name__
                    record(False, "Bedrock access", f"{model}: {code}", warning=True)
            else:
                record(False, "Bedrock access", f"{model}: availability API unavailable", warning=True)
    check("Bedrock models", model_check)
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config")
    args = parser.parse_args(argv)
    rows = verify_account(load_lab_config(args.config))
    print(f"{'STATUS':<6} {'CHECK':<24} DETAIL")
    for status, name, detail in rows:
        print(f"{status:<6} {name:<24} {detail}")
    return int(any(status == "FAIL" for status, _, _ in rows))


if __name__ == "__main__":
    raise SystemExit(main())
