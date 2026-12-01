"""Local, optional image detection endpoint; never accepts simulator actor state."""

import asyncio
import os
import threading
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request


router = APIRouter(prefix="/api/perception", tags=["perception"])
ROOT = Path(__file__).resolve().parent
MODEL_DIR = ROOT / "models"
MAX_IMAGE_BYTES = 2 * 1024 * 1024
_models = {}
_lock = threading.Lock()
COCO_ROAD_CLASSES = {"person", "bicycle", "car", "motorcycle", "bus", "truck", "cow", "horse", "sheep", "dog", "traffic light", "stop sign"}
ALIASES = {"person": "pedestrian", "cow": "cattle", "motorcycle": "two_wheeler"}


def model_path():
    """Prefer explicitly trained weights; never download weights on a request."""
    configured = os.environ.get("SIH_YOLO_WEIGHTS")
    if configured:
        return Path(configured).expanduser().resolve()
    trained = MODEL_DIR / "best.pt"
    return trained if trained.is_file() else MODEL_DIR / "yolov8n.pt"


def infer_image(data: bytes):
    import cv2
    import numpy as np
    import torch
    from ultralytics import YOLO

    image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None or image.shape[0] * image.shape[1] > 4_000_000:
        raise ValueError("Invalid image or image dimensions exceed the limit")
    weights = model_path()
    if not weights.is_file():
        raise FileNotFoundError("No YOLOv8 weights found; see perception/README.md")

    base = MODEL_DIR / "yolov8n.pt"
    model_paths = [weights]
    # Fine-tuning a six-class head replaces the pretrained COCO head. Keep the
    # original YOLOv8 model alongside it for general road-object classes.
    if weights != base and base.is_file():
        model_paths.append(base)
    with _lock:
        torch.set_num_threads(2)
        boxes = []
        for path in model_paths:
            if path not in _models:
                _models[path] = YOLO(str(path))
            result = _models[path].predict(source=image, imgsz=320, conf=0.25, device="cpu", verbose=False)[0]
            for box in result.boxes:
                index = int(box.cls[0])
                name = str(result.names[index])
                if path == base and name not in COCO_ROAD_CLASSES:
                    continue
                x1, y1, x2, y2 = (float(value) for value in box.xyxy[0].tolist())
                boxes.append({
                    "name": ALIASES.get(name, name),
                    "confidence": float(box.conf[0]),
                    "box": [x1, y1, x2, y2],
                })

    # Remove overlapping duplicate predictions from the two models.
    kept = []
    for candidate in sorted(boxes, key=lambda item: item['confidence'], reverse=True):
        def overlaps(other):
            if candidate['name'] != other['name']:
                return False
            a, b = candidate['box'], other['box']
            intersection = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
            area_a = max(0, a[2] - a[0]) * max(0, a[3] - a[1])
            area_b = max(0, b[2] - b[0]) * max(0, b[3] - b[1])
            return intersection / max(1e-9, area_a + area_b - intersection) > 0.5
        if not any(overlaps(other) for other in kept):
            kept.append(candidate)
    return {
        "width": image.shape[1], "height": image.shape[0],
        "detections": kept,
        "model": weights.name,
        "trained_for_project": weights != base,
        "general_model": base.name if len(model_paths) > 1 else None,
    }


@router.post("/detect")
async def detect(request: Request):
    if request.headers.get("content-type", "").split(";")[0] not in ("image/jpeg", "image/png"):
        raise HTTPException(status_code=415, detail="Expected an image/jpeg or image/png body")
    body = await request.body()
    if not body or len(body) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image body is empty or too large")
    try:
        return await asyncio.to_thread(infer_image, body)
    except (ImportError, FileNotFoundError) as exc:
        raise HTTPException(status_code=503, detail=f"YOLO unavailable: {exc}") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
