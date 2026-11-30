"""Shared configuration and AWS helpers for the lab scripts."""
from pathlib import Path
import time

import boto3
import yaml

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = ROOT / "configs" / "aws_lab.yaml"
_REQUIRED = {
    "region": None, "project": None, "bucket": None, "kms_key_alias": None,
    "execution_role_name": None,
    "budget": {"name": None, "limit_usd": None, "thresholds_pct": None},
    "prefixes": {key: None for key in ("incoming", "results", "models", "kb", "batch", "a2i")},
    "bedrock": {"claude_model_id": None, "embedding_model_id": None},
    "a2i": {"tau": None}, "tags": {"project": None},
}


def load_lab_config(path=None) -> dict:
    """Read the lab configuration and identify missing required fields."""
    config_path = Path(path) if path is not None else DEFAULT_CONFIG
    with config_path.open(encoding="utf-8") as stream:
        config = yaml.safe_load(stream)

    def validate(value, required, prefix=""):
        if not isinstance(value, dict):
            raise ValueError(f"Expected a mapping at {prefix or 'config'}")
        for key, nested in required.items():
            name = f"{prefix}.{key}" if prefix else key
            if key not in value or value[key] is None or value[key] == "":
                raise ValueError(f"Missing required config key: {name}")
            if nested is not None:
                validate(value[key], nested, name)

    validate(config, _REQUIRED)
    return config


def make_client(service, config, session=None):
    """Create an AWS client in the configured region."""
    return (session or boto3.Session()).client(service, region_name=config["region"])


def standard_tags(config, lab) -> list[dict]:
    """Return project tags plus the requested lab identifier."""
    return [{"Key": str(key), "Value": str(value)} for key, value in
            {**config["tags"], "project": config["project"], "lab": lab}.items()]


def wait_until(predicate, timeout_s, interval_s):
    """Wait until predicate succeeds, returning false after the timeout."""
    deadline = time.monotonic() + timeout_s
    while True:
        if predicate():
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(interval_s, remaining))
