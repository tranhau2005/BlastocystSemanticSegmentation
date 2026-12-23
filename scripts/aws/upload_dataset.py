"""Preview or upload manifest-approved development images to the lab bucket."""
import argparse
import csv
from pathlib import Path
import random
import re

from common import ROOT, load_lab_config, make_client

MANIFEST = ROOT / "manifests" / "blastocyst_folds.csv"
IMAGE_DIR = ROOT / "data" / "blastocyst" / "semantic" / "images" / "train"


def select_images(manifest, image_dir, n_batch, n_samples, seed=42):
    """Return two disjoint seeded selections of manifest image IDs."""
    if n_batch < 0 or n_samples < 0:
        raise ValueError("Image counts must be non-negative")
    with Path(manifest).open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames or "image_id" not in reader.fieldnames:
            raise ValueError("Manifest must contain an image_id column")
        ids = [row["image_id"] for row in reader]
    if any(not image_id or image_id in {".", ".."} or "/" in image_id or "\\" in image_id for image_id in ids):
        raise ValueError("Manifest contains an invalid image_id")
    if len(ids) != len(set(ids)):
        raise ValueError("Manifest contains duplicate image IDs")
    count = n_batch + n_samples
    if count > len(ids):
        raise ValueError(f"Requested {count} images but manifest contains only {len(ids)}")
    selected = random.Random(seed).sample(sorted(ids), count)
    for image_id in selected:
        path = Path(image_dir) / f"{image_id}.BMP"
        if not path.is_file():
            raise FileNotFoundError(f"Manifest image file is missing: {path}")
    return selected[:n_batch], selected[n_batch:]


def s3_key_name(image_id):
    """Normalize an image ID into a lowercase-extension BMP object name."""
    return re.sub(r"[^A-Za-z0-9._-]", "_", image_id) + ".bmp"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config")
    parser.add_argument("--n-batch", type=int, default=20)
    parser.add_argument("--n-samples", type=int, default=5)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--yes", action="store_true", help="Upload the listed images")
    args = parser.parse_args(argv)
    config = load_lab_config(args.config)
    batch, samples = select_images(MANIFEST, IMAGE_DIR, args.n_batch, args.n_samples, args.seed)
    prefixes = config["prefixes"]
    destinations = [(image_id, f"{prefixes['batch'].rstrip('/')}/input/{s3_key_name(image_id)}") for image_id in batch]
    destinations += [(image_id, f"{prefixes['samples'].rstrip('/')}/{s3_key_name(image_id)}") for image_id in samples]
    names = [s3_key_name(image_id) for image_id in batch + samples]
    if len(names) != len(set(names)):
        raise ValueError("Selected image IDs collide after S3 key normalization")
    for image_id, key in destinations:
        print(f"{image_id} -> {key}")
    if args.yes:
        owner = make_client("sts", config).get_caller_identity()["Account"]
        s3 = make_client("s3", config)
        for image_id, key in destinations:
            with (IMAGE_DIR / f"{image_id}.BMP").open("rb") as image:
                s3.put_object(Bucket=config["bucket"], Key=key, Body=image.read(),
                              ContentType="image/bmp", ExpectedBucketOwner=owner)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
