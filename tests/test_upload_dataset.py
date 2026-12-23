"""Offline coverage for manifest selection and dataset upload."""
import csv
from pathlib import Path
import sys

import boto3
from botocore.stub import Stubber
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "aws"))
import common
import upload_dataset


@pytest.fixture
def dataset(tmp_path, monkeypatch):
    images = tmp_path / "train"
    images.mkdir()
    ids = ["alpha space", "beta", "gamma", "delta"]
    for image_id in ids + ["not-in-manifest"]:
        (images / f"{image_id}.BMP").write_bytes(f"image {image_id}".encode())
    manifest = tmp_path / "folds.csv"
    with manifest.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["image_id", "fold"])
        writer.writerows((image_id, 0) for image_id in ids)
    monkeypatch.setattr(upload_dataset, "MANIFEST", manifest)
    monkeypatch.setattr(upload_dataset, "IMAGE_DIR", images)
    config = common.load_lab_config()
    config["bucket"] = "example-bucket"
    config["prefixes"]["batch"] = "custom-batch/"
    config["prefixes"]["samples"] = "custom-samples/"
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    return manifest, images, ids, config_path


def test_selection_is_deterministic_disjoint_and_manifest_only(dataset):
    manifest, images, ids, _ = dataset
    batch, samples = upload_dataset.select_images(manifest, images, 2, 2)
    assert (batch, samples) == upload_dataset.select_images(manifest, images, 2, 2)
    assert len(batch) == len(samples) == 2
    assert set(batch).isdisjoint(samples)
    assert set(batch + samples) == set(ids)
    assert "not-in-manifest" not in batch + samples


def test_selection_reports_insufficient_or_missing_images(dataset):
    manifest, images, _, _ = dataset
    with pytest.raises(ValueError, match="Requested 5 images"):
        upload_dataset.select_images(manifest, images, 3, 2)
    (images / "beta.BMP").unlink()
    with pytest.raises(FileNotFoundError, match="beta.BMP"):
        upload_dataset.select_images(manifest, images, 4, 0)


def test_key_name_normalizes_spaces_and_special_characters():
    assert upload_dataset.s3_key_name("Blast 1/é") == "Blast_1__.bmp"


def test_dry_run_prints_keys_without_aws_clients(dataset, monkeypatch, capsys):
    _, _, _, config_path = dataset
    def no_client(*args, **kwargs):
        pytest.fail("Dry run must not create an AWS client")
    monkeypatch.setattr(upload_dataset, "make_client", no_client)
    assert upload_dataset.main(["--config", str(config_path), "--n-batch", "2", "--n-samples", "2"]) == 0
    output = capsys.readouterr().out
    assert "alpha space -> " in output
    assert "alpha_space.bmp" in output
    assert "custom-batch/input/" in output
    assert "custom-samples/" in output


def test_yes_uploads_with_owner_and_content_type(dataset, monkeypatch, capsys):
    manifest, images, _, config_path = dataset
    session = boto3.Session(aws_access_key_id="test", aws_secret_access_key="test", region_name="us-east-1")
    sts, s3 = session.client("sts"), session.client("s3")
    clients = {"sts": sts, "s3": s3}
    monkeypatch.setattr(upload_dataset, "make_client", lambda service, config: clients[service])
    batch, samples = upload_dataset.select_images(manifest, images, 2, 2)
    with Stubber(sts) as sts_stub, Stubber(s3) as s3_stub:
        sts_stub.add_response("get_caller_identity", {"Account": "123456789012"}, {})
        for prefix, ids in (("custom-batch/input/", batch), ("custom-samples/", samples)):
            for image_id in ids:
                key = prefix + upload_dataset.s3_key_name(image_id)
                s3_stub.add_response("put_object", {}, {
                    "Bucket": "example-bucket", "Key": key,
                    "Body": (images / f"{image_id}.BMP").read_bytes(),
                    "ContentType": "image/bmp", "ExpectedBucketOwner": "123456789012",
                })
        assert upload_dataset.main(["--config", str(config_path), "--n-batch", "2", "--n-samples", "2", "--yes"]) == 0
        sts_stub.assert_no_pending_responses()
        s3_stub.assert_no_pending_responses()
    assert len(capsys.readouterr().out.splitlines()) == 4


def test_normalized_collisions_fail_before_upload(dataset, monkeypatch):
    manifest, images, _, config_path = dataset
    manifest.write_text("image_id\na b\na?b\n", encoding="utf-8")
    for image_id in ("a b", "a?b"):
        (images / f"{image_id}.BMP").write_bytes(b"image")
    def no_client(*args, **kwargs):
        pytest.fail("Collision must be detected before AWS access")
    monkeypatch.setattr(upload_dataset, "make_client", no_client)
    with pytest.raises(ValueError, match="collide"):
        upload_dataset.main(["--config", str(config_path), "--n-batch", "1", "--n-samples", "1", "--yes"])
