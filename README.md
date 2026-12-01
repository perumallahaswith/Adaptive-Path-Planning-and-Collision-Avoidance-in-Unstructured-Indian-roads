# Adaptive Path Planning and Collision Avoidance in Unstructured Indian Roads

> An SIH 2026 research and simulation prototype for investigating perception, planning, and collision avoidance in mixed, imperfect Indian-road environments.

The project combines a MATLAB closed-loop driving stack with an interactive Three.js digital twin. It models scenarios such as cattle crossings, dense markets, unmarked village roads, two-wheelers filtering through traffic, stalled vehicles, road hazards, and adverse weather.

It is a research and demonstration project, **not** a road-tested, safety-certified, or production autonomous-driving system.

## What's new: fine-tuned YOLOv8 camera perception

The browser simulator can now render a forward-facing camera frame and submit that image to a **local, fine-tuned YOLOv8 model**. The overlay shows returned boxes and confidence scores for these project classes:

`pothole`, `autorickshaw`, `two_wheeler`, `cattle`, `pushcart`, and `pedestrian`.

- The API is `POST /api/perception/detect` and accepts only a JPEG or PNG frame (up to 2 MB).
- The selected checkpoint is `perception/models/best.pt`. Set `SIH_YOLO_WEIGHTS` before server start to use another trusted local checkpoint.
- The service also runs local `yolov8n.pt` COCO weights, when available, so common road classes not represented by the six-class fine-tuned head are retained. Same-class overlaps are deduplicated.
- The fine-tuned model and all inference run locally; camera frames are not uploaded to a third party.
- If the optional AI dependencies or local API are unavailable, the simulator still shows the rendered forward-camera view and labels YOLO as unavailable. Static hosting does not provide inference.

The live planner remains intentionally independent of YOLO results: it continues to use the deterministic simulator sensor/actor state. This makes the model a visual perception experiment rather than an unsupported safety input. See [perception/README.md](perception/README.md) for dataset provenance, measured limitations, and the exact training workflow.

## Highlights

- Fifteen configurable unstructured-road scenarios.
- A local fine-tuned YOLOv8 forward-camera overlay, with an optional pretrained COCO companion model.
- Multi-sensor fusion, track prediction, and a behavioral finite-state machine.
- Quintic candidate-trajectory generation with curvature, risk, smoothness, progress, and offset costs.
- Emergency-stop and safe-stop fallbacks when no feasible path exists.
- Stanley lateral control, longitudinal speed control, and a bicycle-model vehicle plant.
- A WebGL dashboard with scenario controls, telemetry, weather modes, camera views, and a live local-inference status.

## Architecture

```text
Forward camera render ──> local YOLOv8 endpoint ──> visual detection overlay
                                                           │
Scenario actors ──> simulator sensor model ──> tracking and prediction
                                                   │
                                                   v
                                      behavioral state machine
                                                   │
                                                   v
                                   trajectory planner and controllers
                                                   │
                                                   v
                                     bicycle-model vehicle and telemetry
```

The YOLO path is deliberately display-only in this prototype. The MATLAB entry point is [src/run_full_pipeline.m](src/run_full_pipeline.m); the frontend is in [simulator/](simulator/); the FastAPI/WebSocket bridge is [server/bridge_server.py](server/bridge_server.py).

## Quick start

### Simulator only

The browser simulator runs without MATLAB or the YOLO packages:

```powershell
python -m pip install -r requirements.txt
python run_simulator.py
```

The launcher selects a free local port and opens the simulator. It uses FastAPI when available and otherwise falls back to a static server. The static fallback cannot serve the YOLO endpoint.

### Simulator with the fine-tuned YOLOv8 overlay

Use Python 3.10+ and run the server from the environment where Ultralytics is installed. The commands below install CPU PyTorch; the current inference service runs on CPU.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
.\.venv\Scripts\python.exe -m pip install -r perception\requirements.txt
.\.venv\Scripts\python.exe run_simulator.py
```

Open the port printed by the launcher. The camera panel will show `YOLOv8 fine-tuned (experimental)` after a successful response. For a fixed development port:

```powershell
.\.venv\Scripts\python.exe -m uvicorn server.bridge_server:app --host 127.0.0.1 --port 8000
```

Then open <http://127.0.0.1:8000/simulator/>. Do not load untrusted `.pt` checkpoint files.

### MATLAB pipeline

MATLAB workflows require MATLAB plus the toolboxes used by the scenario scripts, including Automated Driving Toolbox.

```matlab
addpath(genpath('src'));
addpath(genpath('scenarios'));
addpath(genpath('tests'));
test_all_scenarios();
```

To run one scenario:

```matlab
history = run_full_pipeline('cattle_crossing');
```

## Validate the YOLO feature

Prepare the dataset and synthetic samples described in [perception/README.md](perception/README.md), then start the FastAPI server on port 8000 and run:

```powershell
.\.venv\Scripts\python.exe perception\evaluate.py perception\models\best.pt
.\.venv\Scripts\python.exe tests\verify_yolo_perception.py
.\.venv\Scripts\python.exe perception\yolo_camera_browser_test.py
```

The endpoint smoke test checks known synthetic frames; the browser check confirms that the live camera calls the API, draws returned boxes, expires stale results, and keeps rendering during inference. Read the limitations before interpreting either check as performance evidence.

## Repository layout

| Path | Purpose |
| --- | --- |
| [src/](src/) | MATLAB perception, prediction, planning, decision, control, scenario, and metrics modules |
| [scenarios/](scenarios/) | MATLAB scenario construction and visualization scripts |
| [planners/](planners/) | Standalone adaptive path-planner implementation |
| [perception/](perception/) | YOLOv8 service, data preparation, training, evaluation, checkpoints, and perception notes |
| [tests/](tests/) | MATLAB regression tests and Python YOLO/browser checks |
| [simulator/](simulator/) | Three.js/WebGL digital twin and forward-camera UI |
| [server/](server/) | FastAPI, WebSocket, static-file, and local inference bridge |
| [datasets/](datasets/) | Sample imagery, annotations, hybrid datasets, agent catalog, and synthetic logs |
| [docs/](docs/) | Architecture, benchmark, implementation, and viva documentation |

## Fine-tuning data and limitations

The experimental hybrid dataset mixes local sample annotations, an IVCNZ pothole subset, optional Tuk Tuk data, and limited synthetic simulator frames. The selected checkpoint was fine-tuned from YOLOv8n on 418 images; its held-out split is small, class-imbalanced, and partly synthetic. It must not be interpreted as proof of robust detection, especially for potholes, rare classes, weather, night scenes, or real-road deployment.

Training instructions, class mapping, checkpoint evaluation results, data provenance, and licensing notes are in [perception/README.md](perception/README.md). Reported simulation results elsewhere in the repository are not real-world vehicle safety claims.

## Deployment

### Static demo

The contents of [simulator/](simulator/) can be deployed to GitHub Pages, Netlify, or Vercel. Set `simulator` as the publish directory where applicable. Scenario logic and the rendered camera remain available, but the local FastAPI endpoint and YOLO inference do not run on a static host.

### Full backend

Keep the current FastAPI bridge local or on a protected demo environment. Before exposing it publicly, remove or protect the MATLAB execution endpoint, restrict CORS, add authentication and secrets management, and review model/data licenses.

## Data and licensing

Dataset provenance and annotation notes are documented in [datasets/DATASET_MANIFEST.md](datasets/DATASET_MANIFEST.md) and [perception/README.md](perception/README.md). Review every upstream source's terms before redistributing assets or model weights. No repository-wide licence has been selected.
