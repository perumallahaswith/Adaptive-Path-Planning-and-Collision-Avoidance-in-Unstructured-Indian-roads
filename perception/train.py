"""Experimental CPU-friendly fine tuning of local YOLOv8 weights."""

import argparse
from pathlib import Path

import torch
from ultralytics import YOLO


ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--data', type=Path, default=ROOT / 'datasets/perception_hybrid_sim/data.yaml')
    parser.add_argument('--weights', type=Path, default=ROOT / 'perception/models/yolov8n.pt')
    parser.add_argument('--epochs', type=int, default=3)
    parser.add_argument('--imgsz', type=int, default=320)
    parser.add_argument('--batch', type=int, default=2)
    parser.add_argument('--workers', type=int, default=0)
    args = parser.parse_args()
    if not args.data.is_file() or not args.weights.is_file():
        parser.error('Prepared data.yaml and pretrained weights must exist locally')
    torch.set_num_threads(2)
    model = YOLO(str(args.weights))
    model.train(data=str(args.data), epochs=args.epochs, imgsz=args.imgsz, batch=args.batch,
                workers=args.workers, device='cpu', amp=False, cache=False,
                project=str(ROOT / 'output/perception_training'), name='hybrid', exist_ok=False,
                seed=42, plots=False, pretrained=True)
    print('Finished. Inspect validation metrics before explicitly selecting a checkpoint for the service.')


if __name__ == '__main__':
    main()
