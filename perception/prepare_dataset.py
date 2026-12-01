"""Prepare a small, reproducible hybrid YOLO dataset without modifying sources.

The IVCNZ pothole archive and local sample annotations are incomplete with
respect to other objects in their images. This is an experiment, not a
production-quality driving dataset. A split happens before any duplication.
"""

import argparse
import hashlib
import json
import random
import shutil
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ARCHIVE = ROOT / "datasets/perception_sources/Pothole.Dataset.IVCNZ.zip"
DEFAULT_OUTPUT = ROOT / "datasets/perception_hybrid"
NAMES = ["pothole", "autorickshaw", "two_wheeler", "cattle", "pushcart", "pedestrian"]


def valid_labels(raw, allowed):
    lines = []
    for line in raw.splitlines():
        parts = line.split()
        if len(parts) != 5:
            raise ValueError(f"Malformed YOLO annotation: {line!r}")
        cls = int(parts[0])
        coords = [float(x) for x in parts[1:]]
        if cls not in allowed or any(not 0 <= x <= 1 for x in coords) or coords[2] <= 0 or coords[3] <= 0:
            raise ValueError(f"Invalid YOLO annotation: {line!r}")
        lines.append(f"{cls} " + " ".join(f"{value:.6f}" for value in coords))
    return "\n".join(lines) + ("\n" if lines else "")


def split_records(records, seed):
    rng = random.Random(seed)
    records = list(records)
    rng.shuffle(records)
    n = len(records)
    if n < 3:
        raise ValueError("At least three pothole images are needed for a split")
    val = max(1, n // 10)
    test = max(1, n // 10)
    return {"val": records[:val], "test": records[val:val + test], "train": records[val + test:]}


def prepare(archive, out, max_potholes, seed, tuktuk=None, simulator=None):
    if out.exists():
        raise FileExistsError(f"Refusing to overwrite existing dataset directory: {out}")
    for split in ("train", "val", "test"):
        (out / "images" / split).mkdir(parents=True, exist_ok=False)
        (out / "labels" / split).mkdir(parents=True, exist_ok=False)
    counts = {split: {name: 0 for name in NAMES} for split in ("train", "val", "test")}
    manifest = []
    with zipfile.ZipFile(archive) as source:
        items = {Path(info.filename.replace('\\', '/')).name.lower(): info for info in source.infolist() if not info.is_dir()}
        images = sorted(name for name in items if Path(name).suffix in {".jpg", ".jpeg", ".png"} and Path(name).with_suffix('.txt').name in items)
        random.Random(seed).shuffle(images)
        if max_potholes:
            images = images[:max_potholes]
        for split, names in split_records(images, seed).items():
            for index, name in enumerate(names):
                image_data = source.read(items[name])
                label_data = source.read(items[Path(name).with_suffix('.txt').name]).decode("utf-8-sig")
                labels = valid_labels(label_data, {0})
                dest_stem = f"ivcnz_{split}_{index:05d}"
                (out / 'images' / split / (dest_stem + Path(name).suffix)).write_bytes(image_data)
                (out / 'labels' / split / (dest_stem + '.txt')).write_text(labels, encoding='utf-8')
                counts[split]['pothole'] += len(labels.splitlines())
                manifest.append({"source": "IVCNZ", "original": name, "split": split, "sha256": hashlib.sha256(image_data).hexdigest()})

    # Original ids 1..5 match NAMES. Only one of each two source images is
    # allocated to validation; there is no independent test for these classes.
    for category in sorted((ROOT / 'datasets/raw_samples').iterdir()):
        if not category.is_dir():
            continue
        images = sorted(category.glob('*.jpg'))
        for index, image in enumerate(images):
            label = ROOT / 'datasets/annotations' / (image.stem + '.txt')
            if not label.is_file():
                continue
            split = 'val' if index == 0 else 'train'
            labels = valid_labels(label.read_text(encoding='utf-8-sig'), set(range(1, 6)))
            stem = f"local_{image.stem}"
            shutil.copyfile(image, out / 'images' / split / (stem + image.suffix.lower()))
            (out / 'labels' / split / (stem + '.txt')).write_text(labels, encoding='utf-8')
            for line in labels.splitlines():
                counts[split][NAMES[int(line.split()[0])]] += 1
            manifest.append({"source": "local_samples", "original": image.name, "split": split, "sha256": hashlib.sha256(image.read_bytes()).hexdigest()})

    if tuktuk:
        for split in ('train', 'val', 'test'):
            for image in sorted((tuktuk / 'images' / split).glob('*')):
                label = tuktuk / 'labels' / split / (image.stem + '.txt')
                if not image.is_file() or not label.is_file():
                    continue
                labels = valid_labels(label.read_text(encoding='utf-8-sig'), {1})
                stem = 'tuktuk_' + image.stem
                shutil.copyfile(image, out / 'images' / split / (stem + image.suffix.lower()))
                (out / 'labels' / split / (stem + '.txt')).write_text(labels, encoding='utf-8')
                counts[split]['autorickshaw'] += len(labels.splitlines())
                manifest.append({"source": "tuktuk_coco", "original": image.name, "split": split, "sha256": hashlib.sha256(image.read_bytes()).hexdigest()})

    if simulator:
        for split in ('train', 'val', 'test'):
            for image in sorted((simulator / 'images' / split).glob('*.jpg')):
                label = simulator / 'labels' / split / (image.stem + '.txt')
                if not label.is_file():
                    continue
                labels = valid_labels(label.read_text(encoding='utf-8-sig'), set(range(len(NAMES))))
                stem = 'synthetic_' + image.stem
                shutil.copyfile(image, out / 'images' / split / (stem + image.suffix.lower()))
                (out / 'labels' / split / (stem + '.txt')).write_text(labels, encoding='utf-8')
                for line in labels.splitlines():
                    counts[split][NAMES[int(line.split()[0])]] += 1
                manifest.append({"source": "simulator", "original": image.name, "split": split, "sha256": hashlib.sha256(image.read_bytes()).hexdigest()})

    dataset_yaml = f"path: {out.as_posix()}\ntrain: images/train\nval: images/val\ntest: images/test\nnames:\n" + "".join(f"  {i}: {name}\n" for i, name in enumerate(NAMES))
    (out / 'data.yaml').write_text(dataset_yaml, encoding='utf-8')
    (out / 'manifest.json').write_text(json.dumps({"seed": seed, "counts": counts, "records": manifest}, indent=2), encoding='utf-8')
    print(json.dumps({"output": str(out), "image_count": len(manifest), "instances": counts}, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--archive', type=Path, default=DEFAULT_ARCHIVE)
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument('--max-potholes', type=int, default=160, help='0 means all images')
    parser.add_argument('--seed', type=int, default=42)
    parser.add_argument('--tuktuk', type=Path, help='Optional subset downloaded by fetch_tuktuk.py')
    parser.add_argument('--simulator', type=Path, help='Optional synthetic camera samples')
    args = parser.parse_args()
    prepare(args.archive.resolve(), args.output.resolve(), args.max_potholes, args.seed,
            args.tuktuk.resolve() if args.tuktuk else None, args.simulator.resolve() if args.simulator else None)
