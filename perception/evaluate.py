"""Evaluate a selected checkpoint on the held-out hybrid split."""

import argparse
from pathlib import Path

import torch
from ultralytics import YOLO


ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('weights', type=Path)
    parser.add_argument('--data', type=Path, default=ROOT / 'datasets/perception_hybrid_sim/data.yaml')
    parser.add_argument('--split', choices=('val', 'test'), default='test')
    args = parser.parse_args()
    if not args.weights.is_file() or not args.data.is_file():
        parser.error('Weights and data.yaml must exist')
    torch.set_num_threads(2)
    model = YOLO(str(args.weights))
    model.val(data=str(args.data), split=args.split, imgsz=320, batch=2, workers=0,
              device='cpu', plots=False, project=str(ROOT / 'output/perception_evaluation'),
              name=args.split, exist_ok=False)


if __name__ == '__main__':
    main()
