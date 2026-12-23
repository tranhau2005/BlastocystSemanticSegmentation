"""Invoke the serverless endpoint, inspect latency, and optionally check parity."""
from __future__ import annotations

import argparse
import base64
import io
import json
import tarfile
import tempfile
import time
from pathlib import Path

import numpy as np
from PIL import Image

from common import ROOT, load_lab_config, make_client
from blastocyst_segmentation import CLASSES
from blastocyst_segmentation.evaluation.metrics import dice_score
from blastocyst_segmentation.serving.predictor import load_predictor

CONTENT_TYPES = {".bmp": "image/bmp", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
DEFAULT_OUTPUT = ROOT / "artifacts" / "aws_lab" / "invoke"
DEFAULT_ARCHIVE = ROOT / "artifacts" / "aws_lab" / "model.tar.gz"
PARITY_THRESHOLD = 0.999


def content_type_for(path: str | Path) -> str:
    """Map an image suffix to the ContentType used by the inference handler."""
    suffix = Path(path).suffix.lower()
    if suffix not in CONTENT_TYPES:
        raise ValueError(f"Unsupported image suffix: {suffix or path}")
    return CONTENT_TYPES[suffix]


def read_body(body) -> bytes:
    """Read a botocore payload that is either bytes or a streaming body."""
    data = body.read() if hasattr(body, "read") else body
    return data.encode("utf-8") if isinstance(data, str) else bytes(data)


def decode_response(payload: str | bytes | dict, output_dir: Path) -> dict[str, np.ndarray]:
    """Save endpoint PNGs and the base64-free JSON response; return decoded masks."""
    if isinstance(payload, (str, bytes, bytearray)):
        payload = json.loads(read_body(payload))
    output_dir.mkdir(parents=True, exist_ok=True)
    masks = {}
    for name, encoded in payload["masks"].items():
        data = base64.b64decode(encoded)
        (output_dir / f"{name}.png").write_bytes(data)
        with Image.open(io.BytesIO(data)) as image:
            masks[name] = np.asarray(image.convert("L")) > 0
    (output_dir / "overlay.png").write_bytes(base64.b64decode(payload["overlay"]))
    saved = {key: value for key, value in payload.items() if key not in ("masks", "overlay")}
    (output_dir / "response.json").write_text(json.dumps(saved, indent=2) + "\n", encoding="utf-8")
    return masks


def invoke_repeated(runtime, endpoint_name: str, image_bytes: bytes, content_type: str,
                    repeat: int) -> tuple[bytes, list[float]]:
    """Invoke the endpoint repeatedly and time each call."""
    if repeat < 1:
        raise ValueError("repeat must be at least one")
    latencies = []
    payload = b""
    for _ in range(repeat):
        start = time.perf_counter()
        response = runtime.invoke_endpoint(EndpointName=endpoint_name, Body=image_bytes,
                                           ContentType=content_type, Accept="application/json")
        latencies.append(time.perf_counter() - start)
        payload = read_body(response["Body"])
    return payload, latencies


def report_latency(latencies: list[float]) -> None:
    """Report the first call as cold and the remaining calls as warm."""
    print(f"cold: {latencies[0]:.4f}s")
    warm = latencies[1:]
    if warm:
        print(f"warm: min={min(warm):.4f}s mean={sum(warm) / len(warm):.4f}s ({len(warm)} call(s))")
    else:
        print("warm: no warm calls (use --repeat 2 or more)")


def extract_archive(archive: str | Path, destination: str | Path) -> Path:
    """Extract a model.tar.gz into destination, refusing paths outside it."""
    with tarfile.open(archive, "r:gz") as bundle:
        try:
            bundle.extractall(destination, filter="data")
        except TypeError:  # Python 3.10 has no extraction filters.
            bundle.extractall(destination)
    return Path(destination)


def parity_dice(endpoint_masks: dict[str, np.ndarray], local_masks) -> dict[str, float]:
    """Compare endpoint and local masks per class; two empty masks score 1.0."""
    local = np.asarray(local_masks, dtype=bool)
    if local.ndim != 3 or local.shape[0] != len(CLASSES):
        raise ValueError("Expected three local masks")
    return {name: dice_score(endpoint_masks[name], local[index]) for index, name in enumerate(CLASSES)}


def run_single(config: dict, image: str | Path, repeat: int = 2, parity: bool = False,
               archive: str | Path = DEFAULT_ARCHIVE, output_root: str | Path = DEFAULT_OUTPUT,
               session=None) -> int:
    """Send one image to the endpoint, write PNGs, and print parity if requested."""
    image = Path(image)
    image_bytes = image.read_bytes()
    runtime = make_client("sagemaker-runtime", config, session)
    payload, latencies = invoke_repeated(runtime, config["sagemaker"]["endpoint_name"],
                                         image_bytes, content_type_for(image), repeat)
    report_latency(latencies)
    output_dir = Path(output_root) / image.stem
    masks = decode_response(payload, output_dir)
    print(f"Wrote masks and response.json to {output_dir}")
    if not parity:
        return 0
    with tempfile.TemporaryDirectory() as temporary:
        predictor = load_predictor(extract_archive(archive, temporary))
        local_masks = predictor.predict(image_bytes).masks
    scores = parity_dice(masks, local_masks)
    print("Dice " + " ".join(f"{name}={score:.6f}" for name, score in scores.items()))
    if all(score >= PARITY_THRESHOLD for score in scores.values()):
        print(f"Parity OK (all classes >= {PARITY_THRESHOLD})")
        return 0
    print(f"Parity FAILED (threshold {PARITY_THRESHOLD})")
    return 1


def list_input_keys(s3, bucket: str, prefix: str) -> tuple[str, list[str]]:
    """Return the batch input prefix and every object key below it."""
    input_prefix = f"{prefix.rstrip('/')}/input/"
    keys = []
    token = None
    while True:
        params = {"Bucket": bucket, "Prefix": input_prefix}
        if token:
            params["ContinuationToken"] = token
        page = s3.list_objects_v2(**params)
        keys.extend(item["Key"] for item in page.get("Contents", []) if not item["Key"].endswith("/"))
        token = page.get("NextContinuationToken") if page.get("IsTruncated") else None
        if not token:
            return input_prefix, keys


def output_key_for(prefix: str, relative: str) -> str:
    """Mirror the input path below input/ so nested names cannot collide."""
    return f"{prefix.rstrip('/')}/output/{relative.lstrip('/')}.out"


def run_batch(config: dict, yes: bool = False, session=None) -> int:
    """Invoke the endpoint for each batch image or only print the planned keys."""
    bucket = config["bucket"]
    prefix = config["prefixes"]["batch"]
    s3 = make_client("s3", config, session)
    input_prefix, keys = list_input_keys(s3, bucket, prefix)
    plan = [(key, output_key_for(prefix, key[len(input_prefix):])) for key in keys]
    for key, target in plan:
        print(f"{key} -> s3://{bucket}/{target}")
    if not yes:
        print(f"Dry run: {len(plan)} image(s) planned; pass --yes to invoke and write outputs")
        return 0
    owner = make_client("sts", config, session).get_caller_identity()["Account"]
    runtime = make_client("sagemaker-runtime", config, session)
    latencies = []
    reviews = 0
    for key, target in plan:
        image_bytes = read_body(s3.get_object(Bucket=bucket, Key=key, ExpectedBucketOwner=owner)["Body"])
        start = time.perf_counter()
        response = runtime.invoke_endpoint(EndpointName=config["sagemaker"]["endpoint_name"],
                                           Body=image_bytes, ContentType=content_type_for(key),
                                           Accept="application/json")
        latencies.append(time.perf_counter() - start)
        payload = read_body(response["Body"])
        parsed = json.loads(payload)
        needs_review = bool(parsed.get("confidence", {}).get("needs_review", False))
        reviews += int(needs_review)
        s3.put_object(Bucket=bucket, Key=target, Body=payload, ContentType="application/json",
                      ExpectedBucketOwner=owner)
        print(f"{key[len(input_prefix):]}: {latencies[-1]:.4f}s needs_review={needs_review}")
    count = len(latencies)
    mean_latency = sum(latencies) / count if count else 0.0
    print(f"Summary: count={count} review_rate={reviews / count if count else 0.0:.3f} "
          f"mean_latency={mean_latency:.4f}s")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--image", type=Path, help="Local image to send to the endpoint")
    mode.add_argument("--batch", action="store_true", help="Process every object in batch/input/")
    parser.add_argument("--repeat", type=int, default=2, help="Invocations per image (first is cold)")
    parser.add_argument("--parity", action="store_true", help="Compare endpoint masks with the local model")
    parser.add_argument("--archive", type=Path, default=DEFAULT_ARCHIVE, help="model.tar.gz used by --parity")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT, help="Directory for single-image output")
    parser.add_argument("--yes", action="store_true", help="Perform batch reads, invokes and writes")
    args = parser.parse_args(argv)
    if args.batch and (args.parity or args.repeat != 2):
        parser.error("--parity and --repeat apply only to --image")
    config = load_lab_config(args.config)
    if args.batch:
        return run_batch(config, yes=args.yes)
    return run_single(config, args.image, repeat=args.repeat, parity=args.parity,
                      archive=args.archive, output_root=args.output_dir)


if __name__ == "__main__":
    raise SystemExit(main())
