"""Fetch a reproducible subset of the CC-BY-4.0 Tuk Tuk COCO dataset."""

import argparse
import concurrent.futures
import json
import random
import urllib.parse
import urllib.request
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BASE = 'https://huggingface.co/datasets/shravya11/tuk-tuk-detection/resolve/main/'


def get(path):
    request = urllib.request.Request(BASE + urllib.parse.quote(path, safe='/'), headers={'User-Agent': 'SIH-perception-research/1.0'})
    with urllib.request.urlopen(request, timeout=45) as response:
        return response.read()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=ROOT / 'datasets/perception_sources/tuktuk')
    parser.add_argument('--train', type=int, default=100)
    parser.add_argument('--val', type=int, default=20)
    parser.add_argument('--test', type=int, default=20)
    parser.add_argument('--seed', type=int, default=42)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(f'Refusing to overwrite {args.output}')
    args.output.mkdir(parents=True)
    for remote_split, split, limit in [('train', 'train', args.train), ('valid', 'val', args.val), ('test', 'test', args.test)]:
        content = get(f'{remote_split}/_annotations.coco.json')
        coco = json.loads(content)
        annotations = {}
        for ann in coco['annotations']:
            if ann.get('iscrowd', 0):
                continue
            annotations.setdefault(ann['image_id'], []).append(ann)
        candidates = [im for im in coco['images'] if annotations.get(im['id'])]
        random.Random(args.seed).shuffle(candidates)
        selected = candidates[:limit]
        image_dir = args.output / 'images' / split
        label_dir = args.output / 'labels' / split
        image_dir.mkdir(parents=True)
        label_dir.mkdir(parents=True)

        def download(im):
            name = Path(im['file_name']).name
            if name != im['file_name']:
                raise ValueError('Unexpected image path in COCO metadata')
            data = get(f'{remote_split}/{name}')
            labels = []
            for ann in annotations[im['id']]:
                x, y, w, h = ann['bbox']
                width, height = im['width'], im['height']
                x1, y1 = max(0, x), max(0, y)
                x2, y2 = min(width, x + w), min(height, y + h)
                if x2 <= x1 or y2 <= y1:
                    continue
                labels.append(f'1 {(x1+x2)/(2*width):.6f} {(y1+y2)/(2*height):.6f} {(x2-x1)/width:.6f} {(y2-y1)/height:.6f}')
            if not labels:
                raise ValueError(f'No valid boxes: {name}')
            (image_dir / name).write_bytes(data)
            (label_dir / (Path(name).stem + '.txt')).write_text('\n'.join(labels) + '\n', encoding='utf-8')
            return name

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            downloaded = list(pool.map(download, selected))
        print(f'{split}: {len(downloaded)} images', flush=True)
    (args.output / 'SOURCE.txt').write_text(
        'Source: https://huggingface.co/datasets/shravya11/tuk-tuk-detection\n'
        'Subset: root Tuk Tuk COCO train/valid/test; source card lists CC BY 4.0.\n'
        'Original source: https://universe.roboflow.com/ (see dataset card for details).\n'
        'Dataset source attribution and image-by-image licensing remain to be verified.\n', encoding='utf-8')


if __name__ == '__main__':
    main()
