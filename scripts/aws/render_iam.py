"""Render the IAM policy for pasting into the AWS Console."""
import argparse
import json
from string import Template

from common import ROOT, load_lab_config, make_client


def render_policy(config, account_id):
    path = ROOT / "deploy" / "aws" / "iam" / "lab-execution-policy.json"
    values = {key: config[key] for key in ("bucket", "region", "kms_key_alias")}
    values["account_id"] = account_id
    # Substitute JSON-escaped values so configuration cannot corrupt the document.
    text = path.read_text(encoding="utf-8")
    escaped = {key: json.dumps(str(value))[1:-1] for key, value in values.items()}
    return json.loads(Template(text).substitute(escaped))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config")
    parser.add_argument("--account-id")
    args = parser.parse_args(argv)
    config = load_lab_config(args.config)
    account_id = args.account_id or make_client("sts", config).get_caller_identity()["Account"]
    print(json.dumps(render_policy(config, account_id), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
