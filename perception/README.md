# Fine-tuned YOLOv8 camera perception

The simulator's onboard ADAS camera renders a forward-facing WebGL frame and submits that image to the local `POST /api/perception/detect` endpoint. The returned YOLOv8 boxes and confidence values are drawn in the browser; boxes are not generated from simulator actor coordinates.

This detector is **display-only**. The motion planner continues to consume the deterministic simulator sensor/actor model, not the browser detector's boxes. This separation avoids presenting an experimental image detector as a safety-critical planning input. The forward camera remains visible if inference is unavailable, and the UI reports the unavailable state instead of substituting simulated detections.

## Setup and run

This is intended for local development. PyTorch and Ultralytics are separate from the original runtime dependencies. Ultralytics offers AGPL-3.0 and enterprise licensing; review the license before distribution or commercial use.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
.\.venv\Scripts\python.exe -m pip install -r perception\requirements.txt
.\.venv\Scripts\python.exe run_simulator.py
```

Use the printed port. The server must be started from this environment for the camera to use inference. The default model path is `perception/models/best.pt` if present, otherwise `perception/models/yolov8n.pt` (pretrained COCO classes; this fallback does **not** include potholes or auto-rickshaws as dedicated classes). When custom weights are present, the base COCO model also runs for common road classes so those classes are not lost when the custom head is trained. Overlapping same-class boxes are deduplicated; running both models costs additional CPU time. Set `SIH_YOLO_WEIGHTS` before starting the server to select a trusted local checkpoint. Do not load untrusted checkpoint files.

Inference stays on the local machine; camera frames are not uploaded to an external service. The browser sends JPEG frames no larger than 2 MB, requests inference at a bounded rate, retains only fresh results, and retries a missing endpoint after a short delay. A static deployment has no local API and therefore no YOLO boxes.

## Experimental hybrid dataset and fine tuning

`prepare_dataset.py` combines the repository's ten existing sample images/YOLO labels with an independently downloaded [IVCNZ pothole dataset](https://github.com/jaygala24/pothole-detection) and optionally the [Tuk Tuk detection dataset](https://huggingface.co/datasets/shravya11/tuk-tuk-detection). The IVCNZ repository describes 1,243 web-sourced annotated pothole images and requests citation of Chitale et al., *Pothole Detection and Dimension Estimation System using Deep Learning (YOLO) and Image Processing*, IVCNZ 2020, DOI 10.1109/IVCNZ51579.2020.9290547. The repository has an MIT license file, but image-by-image rights for the web-sourced data have not been verified. The Tuk Tuk dataset card lists CC BY 4.0; its underlying image attribution and licences should be verified before redistribution.

The original sample classes map as follows: `0=pothole`, `1=autorickshaw`, `2=two_wheeler`, `3=cattle`, `4=pushcart`, `5=pedestrian`. The local images have only two images per category and hand-authored annotations; neither their completeness nor quality is verified. Pothole-only images can contain other, unlabelled traffic objects. The example below adds 100 Tuk Tuk training images, 20 validation and 20 test images, plus at most 160 pothole images and synthetic simulator frames. The synthetic labels are generated from projected 3D mesh bounds during dataset preparation, not during live inference; their geometry and scene variations are limited. One local real image per category is used for validation; there are no independent real test images for the other local classes. It is a smoke-test dataset, severely imbalanced and insufficient to substantiate robust detection of Indian traffic. No unlabelled road object should be treated as absent in a safety-critical application.

Download the IVCNZ dataset archive from the linked upstream project and place it at `datasets/perception_sources/Pothole.Dataset.IVCNZ.zip`. Training data and generated datasets are not included in the repository. Create a new dataset directory, then run a small CPU experiment (the generator requires Chrome on Windows):

```powershell
.\.venv\Scripts\python.exe perception\fetch_tuktuk.py
# Start the simulator server on port 8000 in another terminal first.
.\.venv\Scripts\python.exe perception\generate_simulator_samples.py
.\.venv\Scripts\python.exe perception\prepare_dataset.py --output datasets\perception_hybrid_sim --tuktuk datasets\perception_sources\tuktuk --simulator datasets\perception_sources\simulator
.\.venv\Scripts\python.exe perception\train.py --epochs 3 --imgsz 320 --batch 2
```

The preparer refuses to overwrite an existing output directory, keeps sources unchanged, uses a deterministic split and writes a manifest. See `--help` for paths, seed and `--max-potholes 0` to use all archive images. Training writes under `output/perception_training/`; it does not automatically promote weights. After reviewing the actual held-out metrics, copy a suitable `weights/best.pt` to `perception/models/best.pt` and restart the server. Validation set performance on this very small, incomplete dataset is not a credible deployment benchmark.

## Checkpoint from this experiment

The selected `perception/models/best.pt` was fine-tuned from the YOLOv8n COCO weights for three epochs and then another 15 epochs on the 418-image hybrid dataset. Its SHA-256 is `fcc40bb382ead83cd16f9ef96859a9ccfde4af00901c4bc27c5382f9b73b058f`. The held-out test split contains 54 images. Ultralytics reported overall mAP50 of 0.870, but this is dominated by classes with only three synthetic test examples each. Pothole mAP50 was 0.437 and reported pothole recall was only 0.323 across 65 labelled potholes; auto-rickshaw mAP50 was 0.781. These numbers are not evidence of real-world reliability, and the evaluator's reported recall operating point is not necessarily the service's 0.25 confidence threshold. Several images may be related, and the simulator test shares scene and mesh assets with training.

Earlier browser testing verified that one rendered pothole produced a model box. At the service's confidence threshold, a separate check detected the correct class in only one of three held-out synthetic pothole frames and two of three synthetic pedestrian frames. **Potholes and other obstacles can be missed. This model is experimental and must not be used for real driving or safety decisions.**

After preparing the hybrid dataset and simulator test samples as above, run the held-out evaluation and endpoint smoke test (start the simulator server on port 8000 first):

```powershell
.\.venv\Scripts\python.exe perception\evaluate.py perception\models\best.pt
.\.venv\Scripts\python.exe tests\verify_yolo_perception.py
```

The [India Driving Dataset](https://indiadrivingdata.org/) download requires account login and applicable dataset terms. [BharatPotHole](https://github.com/smlab-niser/iWatchRoad#dataset) is separately distributed via Kaggle; neither is included or claimed in this experiment. To build a representative hybrid model, obtain the authorized datasets, retain source-specific splits, reconcile class IDs and licensing, review annotations and add sufficiently diverse annotated simulator frames and real imagery. The simulator has stylized meshes, so a detector trained only on photographs may produce no detections on its rendered images.
