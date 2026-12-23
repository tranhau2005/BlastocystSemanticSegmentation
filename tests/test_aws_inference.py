"""Offline tests for the L2 inference scripts; every AWS call is stubbed."""
from contextlib import ExitStack
import base64
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import sys
import tarfile
from types import SimpleNamespace

import boto3
from botocore.stub import Stubber
import numpy as np
from PIL import Image
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "aws"))
import common
import invoke_endpoint
import run_batch_transform

ACCOUNT = "123456789012"
ENDPOINT = "embryolens-lite-serverless"
JOB_NAME = "embryolens-lite-batch-20261201-132700"
CLASSES = ("ICM", "TE", "ZP")


@pytest.fixture
def config(tmp_path):
    value = common.load_lab_config()
    value["bucket"] = "embryolens-lite-example"
    path = tmp_path / "lab.yaml"
    path.write_text(yaml.safe_dump(value))
    return value, path


@pytest.fixture
def aws(monkeypatch):
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    session = boto3.Session(aws_access_key_id="test", aws_secret_access_key="test", region_name="us-east-1")
    names = ("sagemaker-runtime", "s3", "sts", "service-quotas", "sagemaker")
    clients = {name: session.client(name) for name in names}
    stubs = {name: Stubber(client) for name, client in clients.items()}

    class ClientSession:
        def client(self, service, region_name):
            assert region_name == "us-east-1"
            return clients[service]

    with ExitStack() as stack:
        for stub in stubs.values():
            stack.enter_context(stub)
        fake_client = lambda service, config, session=None: clients[service]
        monkeypatch.setattr(invoke_endpoint, "make_client", fake_client)
        monkeypatch.setattr(run_batch_transform, "make_client", fake_client)
        yield ClientSession(), stubs, clients
        for stub in stubs.values():
            stub.assert_no_pending_responses()


def image_file(tmp_path, suffix=".png", size=(8, 8)):
    path = tmp_path / f"sample{suffix}"
    Image.new("RGB", size, (180, 120, 90)).save(path)
    return path


def png_bytes(array):
    buffer = io.BytesIO()
    Image.fromarray(np.asarray(array, dtype=np.uint8) * 255).save(buffer, format="PNG")
    return buffer.getvalue()


def sample_masks(size=(8, 8)):
    masks = np.zeros((3, *size), dtype=bool)
    masks[0, 2:4, 2:4] = True
    masks[1, 1:5, 1:3] = True
    masks[2, 3:5, 3:5] = True
    return dict(zip(CLASSES, masks))


def response_body(masks, needs_review=False, size=(8, 8)):
    overlay = png_bytes(np.zeros(size, dtype=bool))
    return json.dumps({
        "masks": {name: base64.b64encode(png_bytes(mask)).decode("ascii") for name, mask in masks.items()},
        "overlay": base64.b64encode(overlay).decode("ascii"),
        "metrics": {"area_px": {"ICM": 1, "TE": 2, "ZP": 3}},
        "confidence": {"confidence": 0.9, "needs_review": needs_review},
    }).encode("utf-8")


def add_invoke(stubs, body, image_bytes, content_type="image/png"):
    stubs["sagemaker-runtime"].add_response(
        "invoke_endpoint", {"Body": body, "ContentType": "application/json"},
        {"EndpointName": ENDPOINT, "Body": image_bytes, "ContentType": content_type,
         "Accept": "application/json"})


@pytest.mark.parametrize("suffix,expected", [(".bmp", "image/bmp"), (".png", "image/png"),
                                             (".jpg", "image/jpeg"), (".JPEG", "image/jpeg")])
def test_content_type_selection(suffix, expected):
    assert invoke_endpoint.content_type_for(f"image{suffix}") == expected
    with pytest.raises(ValueError, match="Unsupported image suffix"):
        invoke_endpoint.content_type_for("image.tiff")


def test_single_mode_reports_cold_warm_and_writes_files(aws, config, tmp_path, capsys):
    _, config_path = config
    stubs = aws[1]
    image = image_file(tmp_path)
    body = response_body(sample_masks())
    add_invoke(stubs, body, image.read_bytes())
    add_invoke(stubs, body, image.read_bytes())

    code = invoke_endpoint.main(["--config", str(config_path), "--image", str(image),
                                 "--output-dir", str(tmp_path / "out")])
    assert code == 0
    output = capsys.readouterr().out
    assert "cold:" in output and "warm:" in output and "min=" in output and "mean=" in output
    directory = tmp_path / "out" / "sample"
    assert {path.name for path in directory.iterdir()} == {
        "ICM.png", "TE.png", "ZP.png", "overlay.png", "response.json"}
    saved = json.loads((directory / "response.json").read_text())
    assert set(saved) == {"metrics", "confidence"}
    with Image.open(directory / "ICM.png") as decoded:
        assert np.array_equal(np.asarray(decoded.convert("L")) > 0, sample_masks()["ICM"])
    with Image.open(directory / "overlay.png") as decoded:
        assert decoded.size == (8, 8)


@pytest.mark.parametrize("variant,expected_code,expected_text", [
    ("pass", 0, "Parity OK"), ("fail", 1, "Parity FAILED"), ("empty", 0, "ICM=1.000000")])
def test_parity_pass_fail_and_empty_masks(aws, config, tmp_path, monkeypatch, capsys,
                                          variant, expected_code, expected_text):
    _, config_path = config
    stubs = aws[1]
    image = image_file(tmp_path)
    endpoint = sample_masks()
    if variant == "empty":
        endpoint = {name: np.zeros((8, 8), dtype=bool) for name in CLASSES}
    add_invoke(stubs, response_body(endpoint), image.read_bytes())
    local = endpoint.copy()
    if variant == "fail":
        local["ICM"] = local["ICM"].copy()
        local["ICM"][7, 7] = True
    monkeypatch.setattr(invoke_endpoint, "load_predictor",
                        lambda _: SimpleNamespace(predict=lambda _: SimpleNamespace(masks=list(local.values()))))
    archive = tmp_path / "model.tar.gz"
    dummy = tmp_path / "final.pt"
    dummy.write_bytes(b"fake checkpoint")
    with tarfile.open(archive, "w:gz") as bundle:
        bundle.add(dummy, arcname="final.pt")

    code = invoke_endpoint.main(["--config", str(config_path), "--image", str(image), "--repeat", "1",
                                 "--parity", "--archive", str(archive), "--output-dir", str(tmp_path / "out")])
    assert code == expected_code
    output = capsys.readouterr().out
    assert "Dice " in output and expected_text in output
    assert all(f"{name}=" in output for name in CLASSES)


def test_batch_dry_run_preserves_nested_paths_and_makes_no_invoke_or_put(aws, config, tmp_path, capsys):
    _, config_path = config
    stubs = aws[1]
    stubs["s3"].add_response("list_objects_v2", {"Contents": [
        {"Key": "batch/input/a/x.bmp"}, {"Key": "batch/input/b/x.bmp"},
        {"Key": "batch/input/root.bmp"}]},
        {"Bucket": "embryolens-lite-example", "Prefix": "batch/input/"})

    assert invoke_endpoint.main(["--config", str(config_path), "--batch"]) == 0
    output = capsys.readouterr().out
    assert "batch/input/a/x.bmp -> s3://embryolens-lite-example/batch/output/a/x.bmp.out" in output
    assert "batch/input/b/x.bmp -> s3://embryolens-lite-example/batch/output/b/x.bmp.out" in output
    assert "batch/input/root.bmp -> s3://embryolens-lite-example/batch/output/root.bmp.out" in output
    assert len({line.split(" -> ")[-1] for line in output.splitlines() if " -> " in line}) == 3
    assert "Dry run" in output


def test_batch_yes_writes_out_objects(aws, config, tmp_path, capsys):
    _, config_path = config
    stubs = aws[1]
    image = image_file(tmp_path, ".bmp")
    image_bytes = image.read_bytes()
    body = response_body(sample_masks(), needs_review=True)
    stubs["s3"].add_response("list_objects_v2", {"Contents": [{"Key": "batch/input/a/x.bmp"}]},
                             {"Bucket": "embryolens-lite-example", "Prefix": "batch/input/"})
    stubs["sts"].add_response("get_caller_identity",
                              {"Account": ACCOUNT, "Arn": f"arn:aws:iam::{ACCOUNT}:user/test", "UserId": "test"}, {})
    owner = {"Bucket": "embryolens-lite-example", "ExpectedBucketOwner": ACCOUNT}
    stubs["s3"].add_response("get_object", {"Body": image_bytes}, {**owner, "Key": "batch/input/a/x.bmp"})
    add_invoke(stubs, body, image_bytes, content_type="image/bmp")
    stubs["s3"].add_response("put_object", {}, {**owner, "Key": "batch/output/a/x.bmp.out", "Body": body,
                                                "ContentType": "application/json"})

    assert invoke_endpoint.main(["--config", str(config_path), "--batch", "--yes"]) == 0
    output = capsys.readouterr().out
    assert "a/x.bmp:" in output and "needs_review=True" in output
    assert "count=1" in output and "review_rate=1.000" in output and "mean_latency=" in output


def test_transform_dry_run_makes_no_create_call(aws, config, capsys):
    _, config_path = config
    assert run_batch_transform.main(["--config", str(config_path)]) == 0
    output = capsys.readouterr().out
    assert '"SplitType": "None"' in output and '"MaxPayloadInMB": 6' in output
    assert "BatchStrategy" not in output
    assert "s3://embryolens-lite-example/batch/input/" in output
    assert "Dry run" in output


def test_transform_exits_two_when_quota_is_zero(aws, config, capsys):
    _, config_path = config
    stubs = aws[1]
    stubs["service-quotas"].add_response("get_service_quota",
                                         {"Quota": {"QuotaCode": run_batch_transform.QUOTA_ID,
                                                    "ServiceCode": "sagemaker", "Value": 0.0}},
                                         {"ServiceCode": "sagemaker", "QuotaCode": run_batch_transform.QUOTA_ID})
    assert run_batch_transform.main(["--config", str(config_path), "--yes"]) == 2
    assert run_batch_transform.QUOTA_ID in capsys.readouterr().out


def test_transform_request_shape_when_quota_is_one(aws, config, monkeypatch, capsys):
    value, config_path = config
    stubs = aws[1]
    monkeypatch.setattr(run_batch_transform, "batch_job_name", lambda: JOB_NAME)
    request = run_batch_transform.build_request(value, JOB_NAME)
    assert request["TransformInput"]["DataSource"]["S3DataSource"]["S3Uri"] == \
        "s3://embryolens-lite-example/batch/input/"
    assert request["TransformInput"]["SplitType"] == "None"
    # BatchStrategy requires a splittable SplitType; this job uses SplitType=None.
    assert "BatchStrategy" not in request
    assert request["TransformOutput"]["AssembleWith"] == "None"
    assert request["TransformOutput"]["KmsKeyId"] == value["kms_key_alias"]
    assert request["TransformResources"] == {"InstanceType": value["sagemaker"]["transform_instance_type"],
                                             "InstanceCount": 1}
    assert {tag["Key"]: tag["Value"] for tag in request["Tags"]}["lab"] == "L2"
    stubs["service-quotas"].add_response("get_service_quota",
                                         {"Quota": {"QuotaCode": run_batch_transform.QUOTA_ID,
                                                    "ServiceCode": "sagemaker", "Value": 1.0}},
                                         {"ServiceCode": "sagemaker", "QuotaCode": run_batch_transform.QUOTA_ID})
    stubs["sagemaker"].add_response("create_transform_job", {"TransformJobArn": f"arn:aws:sagemaker:us-east-1:{ACCOUNT}:transform-job/{JOB_NAME}"}, request)

    assert run_batch_transform.main(["--config", str(config_path), "--yes"]) == 0
    assert JOB_NAME in capsys.readouterr().out


def describe_response(status):
    """Minimal valid describe_transform_job response for Stubber."""
    return {"TransformJobName": JOB_NAME,
            "TransformJobArn": f"arn:aws:sagemaker:us-east-1:{ACCOUNT}:transform-job/{JOB_NAME}",
            "TransformJobStatus": status, "ModelName": "model",
            "TransformInput": {"DataSource": {"S3DataSource": {
                "S3DataType": "S3Prefix", "S3Uri": "s3://embryolens-lite-example/batch/input/"}}},
            "TransformResources": {"InstanceType": "ml.m5.large", "InstanceCount": 1},
            "CreationTime": datetime(2026, 12, 1, tzinfo=timezone.utc)}


def test_transform_wait_prints_final_status(aws, config, monkeypatch, capsys):
    _, config_path = config
    stubs = aws[1]
    value, _ = config
    monkeypatch.setattr(run_batch_transform, "batch_job_name", lambda: JOB_NAME)
    monkeypatch.setattr(run_batch_transform, "wait_until",
                        lambda predicate, timeout_s, interval_s: predicate() or predicate())
    request = run_batch_transform.build_request(value, JOB_NAME)
    stubs["service-quotas"].add_response("get_service_quota",
                                         {"Quota": {"QuotaCode": run_batch_transform.QUOTA_ID,
                                                    "ServiceCode": "sagemaker", "Value": 1.0}},
                                         {"ServiceCode": "sagemaker", "QuotaCode": run_batch_transform.QUOTA_ID})
    stubs["sagemaker"].add_response("create_transform_job", {"TransformJobArn": f"arn:aws:sagemaker:us-east-1:{ACCOUNT}:transform-job/{JOB_NAME}"}, request)
    params = {"TransformJobName": JOB_NAME}
    stubs["sagemaker"].add_response("describe_transform_job", describe_response("InProgress"), params)
    stubs["sagemaker"].add_response("describe_transform_job", describe_response("Completed"), params)

    assert run_batch_transform.main(["--config", str(config_path), "--yes", "--wait"]) == 0
    assert "Final status: Completed" in capsys.readouterr().out
