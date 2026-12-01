"""Smoke-test the retained YOLO endpoint with the local server on port 8000."""

import json
import urllib.request
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
URL = 'http://127.0.0.1:8000/api/perception/detect'


def main():
    samples = ROOT / 'datasets/perception_sources/simulator/images/test'
    for filename, expected in [('sim_0_000.jpg', 'pothole'), ('sim_1_000.jpg', 'autorickshaw')]:
        request = urllib.request.Request(URL, data=(samples / filename).read_bytes(),
                                         headers={'Content-Type': 'image/jpeg'})
        with urllib.request.urlopen(request, timeout=60) as response:
            result = json.load(response)
        if not result.get('trained_for_project'):
            raise AssertionError('The endpoint did not load the fine-tuned model')
        names = [item['name'] for item in result['detections']]
        if expected not in names:
            raise AssertionError(f'{filename}: expected {expected}, got {names}')
        print(f'PASS: {filename} -> {expected}')


if __name__ == '__main__':
    main()
