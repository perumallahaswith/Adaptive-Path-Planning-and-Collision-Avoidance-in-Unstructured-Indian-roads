// Forward-camera renderer with optional local YOLOv8 inference.
//
// The browser sends only pixels rendered from the forward-facing camera to the
// local API. Simulator actor state is deliberately not used to create boxes,
// and the detector output is not fed into the planner. That keeps the digital
// twin's ground-truth planner separate from this experimental perception view.
class ComputerVisionHUD {
  constructor(canvasId) {
    this.canvas = document.getElementById(canvasId);
    this.ctx = this.canvas.getContext('2d');
    this.width = 480;
    this.height = 250;
    this.canvas.width = this.width;
    this.canvas.height = this.height;

    // Keep requests lightweight enough for a local CPU model.
    this.frameWidth = 320;
    this.frameHeight = 192;
    this.camera = new THREE.PerspectiveCamera(65, this.frameWidth / this.frameHeight, 0.1, 100);
    this.target = new THREE.WebGLRenderTarget(this.frameWidth, this.frameHeight);
    this.pixels = new Uint8Array(this.frameWidth * this.frameHeight * 4);
    this.frameCanvas = document.createElement('canvas');
    this.frameCanvas.width = this.frameWidth;
    this.frameCanvas.height = this.frameHeight;
    this.frameContext = this.frameCanvas.getContext('2d');
    this.imageData = this.frameContext.createImageData(this.frameWidth, this.frameHeight);

    this.lastCapture = 0;
    this.detectionInterval = 250;
    this.maxDetectionAge = 1500;
    this.retryDelay = 3000;
    this.nextRequestAt = 0;
    this.detectionFrameTime = 0;
    this.lastInferenceMs = 0;
    this.pending = false;
    this.detections = [];
    this.status = 'Waiting for YOLOv8';
    this.generation = 0;
  }

  reset() {
    this.generation += 1;
    this.detections = [];
    this.status = 'Waiting for YOLOv8';
    this.lastCapture = 0;
    this.detectionFrameTime = 0;
    this.nextRequestAt = 0;
  }

  formatName(name) {
    const names = {
      autorickshaw: 'Auto-rickshaw',
      two_wheeler: 'Two-wheeler',
      pothole: 'Pothole',
      cattle: 'Cattle',
      pushcart: 'Pushcart',
      pedestrian: 'Pedestrian'
    };
    return names[name] || String(name).replace(/_/g, ' ');
  }

  captureFrame(ego, world, obstacles) {
    const yaw = ego.yaw || 0;
    const front = ego.length / 2 + 0.15;
    this.camera.position.set(
      ego.x + front * Math.sin(yaw), ego.y + 1.35,
      ego.z + front * Math.cos(yaw)
    );
    this.camera.lookAt(
      this.camera.position.x + 35 * Math.sin(yaw), ego.y + 0.65,
      this.camera.position.z + 35 * Math.cos(yaw)
    );

    // Do not render planner paths or risk decals into the camera pixels: they
    // encode simulator ground truth and are not visible to a real camera.
    const hidden = [
      ego.group,
      world.ribbonMesh,
      ...(world.candidateFanLines || []),
      ...obstacles.map(actor => actor.riskDecal)
    ].filter(Boolean);
    const visibility = hidden.map(item => item.visible);
    const previousTarget = world.renderer.getRenderTarget();
    try {
      hidden.forEach(item => { item.visible = false; });
      world.renderer.setRenderTarget(this.target);
      world.renderer.render(world.scene, this.camera);
      world.renderer.readRenderTargetPixels(
        this.target, 0, 0, this.frameWidth, this.frameHeight, this.pixels
      );
    } finally {
      world.renderer.setRenderTarget(previousTarget);
      hidden.forEach((item, index) => { item.visible = visibility[index]; });
    }

    // WebGL readback is vertically flipped relative to a 2D canvas.
    const rowBytes = this.frameWidth * 4;
    for (let y = 0; y < this.frameHeight; y += 1) {
      const source = (this.frameHeight - 1 - y) * rowBytes;
      this.imageData.data.set(this.pixels.subarray(source, source + rowBytes), y * rowBytes);
    }
    this.frameContext.putImageData(this.imageData, 0, 0);
  }

  requestDetection(ego, world, obstacles, frameReady = false) {
    const now = performance.now();
    if (this.pending || !world || now - this.lastCapture < this.detectionInterval || now < this.nextRequestAt) return;

    this.pending = true;
    const generation = this.generation;
    try {
      if (!frameReady) this.captureFrame(ego, world, obstacles);
      const frameTime = performance.now();
      this.lastCapture = frameTime;
      const encoded = this.frameCanvas.toDataURL('image/jpeg', 0.82).split(',')[1];
      const binary = atob(encoded);
      const bytes = new Uint8Array(binary.length);
      for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index);
      const blob = new Blob([bytes], { type: 'image/jpeg' });

      (async () => {
        const controller = new AbortController();
        const timeout = setTimeout(() => controller.abort(), 60000);
        try {
          const response = await fetch('/api/perception/detect', {
            method: 'POST',
            headers: { 'Content-Type': 'image/jpeg' },
            body: blob,
            signal: controller.signal
          });
          if (!response.ok) throw new Error('YOLO unavailable (HTTP ' + response.status + ')');
          const result = await response.json();
          if (generation !== this.generation) return;
          this.detectionFrameTime = frameTime;
          this.lastInferenceMs = performance.now() - frameTime;
          this.detections = this.lastInferenceMs <= this.maxDetectionAge
            ? (result.detections || []).map(item => ({
              name: item.name,
              confidence: item.confidence,
              box: item.box
            }))
            : [];
          this.status = this.lastInferenceMs > this.maxDetectionAge
            ? 'YOLO result stale (' + Math.round(this.lastInferenceMs) + ' ms)'
            : result.trained_for_project
              ? 'YOLOv8 fine-tuned (experimental)'
              : 'YOLOv8 pretrained COCO';
          this.nextRequestAt = 0;
        } catch (error) {
          if (generation === this.generation) {
            this.detections = [];
            this.status = 'YOLO unavailable — start the local AI server';
            this.nextRequestAt = performance.now() + this.retryDelay;
          }
        } finally {
          clearTimeout(timeout);
          this.pending = false;
        }
      })();
    } catch (error) {
      this.pending = false;
      this.detections = [];
      this.status = 'Camera capture unavailable';
      this.nextRequestAt = performance.now() + this.retryDelay;
    }
  }

  render(egoVehicle, obstacles, activeState, weather = 'DAY', world = null) {
    try {
      if (world) {
        // Capture continuously so the camera stays live while inference runs.
        this.captureFrame(egoVehicle, world, obstacles);
        this.requestDetection(egoVehicle, world, obstacles, true);
      }
    } catch (error) {
      this.detections = [];
      this.status = 'Camera capture unavailable';
    }

    const age = performance.now() - this.detectionFrameTime;
    if (age > this.maxDetectionAge) this.detections = [];

    const ctx = this.ctx;
    ctx.fillStyle = '#060a14';
    ctx.fillRect(0, 0, this.width, this.height);
    ctx.drawImage(this.frameCanvas, 0, 0, this.width, this.height);

    const scaleX = this.width / this.frameWidth;
    const scaleY = this.height / this.frameHeight;
    ctx.font = 'bold 10px monospace';
    for (const detection of this.detections) {
      const [x1, y1, x2, y2] = detection.box;
      const x = x1 * scaleX;
      const y = y1 * scaleY;
      const width = (x2 - x1) * scaleX;
      const height = (y2 - y1) * scaleY;
      ctx.strokeStyle = '#00ff88';
      ctx.lineWidth = 2;
      ctx.strokeRect(x, y, width, height);
      ctx.fillStyle = '#00ff88';
      ctx.fillText(
        this.formatName(detection.name) + ' ' + (100 * detection.confidence).toFixed(0) + '%',
        x + 2,
        Math.max(12, y - 4)
      );
    }

    ctx.fillStyle = this.status.includes('unavailable') ? '#ffb703' : '#00f0ff';
    const ageLabel = this.detections.length ? ' | boxes ' + Math.round(age) + ' ms old' : '';
    ctx.fillText(this.status + ageLabel, 8, 14);
    return this.detections;
  }
}
