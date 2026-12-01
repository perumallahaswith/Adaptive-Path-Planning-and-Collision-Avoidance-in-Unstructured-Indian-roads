// Camera rendering and optional real YOLOv8 inference. Detection does not
// consume simulator actor positions and does not change the motion planner.
class ComputerVisionHUD {
  constructor(canvasId) {
    this.canvas = document.getElementById(canvasId);
    this.ctx = this.canvas.getContext('2d');
    this.width = 480;
    this.height = 250;
    this.canvas.width = this.width;
    this.canvas.height = this.height;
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
    this.detectionInterval = 150;
    this.maxDetectionAge = 750;
    this.detectionFrameTime = 0;
    this.lastInferenceMs = 0;
    this.lastTiming = null;
    this.pending = false;
    this.detections = [];
    this.detectionFrameTime = 0;
    this.status = 'Waiting for YOLOv8';
    this.generation = 0;
  }

  reset() {
    this.generation += 1;
    this.detections = [];
    this.status = 'Waiting for YOLOv8';
    this.lastCapture = 0;
  }

  formatName(name) {
    const names = { autorickshaw: 'Auto-rickshaw', two_wheeler: 'Two-wheeler',
      pothole: 'Pothole', cattle: 'Cattle', pushcart: 'Pushcart', pedestrian: 'Pedestrian' };
    return names[name] || name.replace(/_/g, ' ');
  }

  captureFrame(ego, world, obstacles) {
    const yaw = ego.yaw || 0;
    const front = ego.length / 2 + 0.15;
    this.camera.position.set(ego.x + front * Math.sin(yaw), ego.y + 1.35,
      ego.z + front * Math.cos(yaw));
    this.camera.lookAt(this.camera.position.x + 35 * Math.sin(yaw), ego.y + 0.65,
      this.camera.position.z + 35 * Math.cos(yaw));

    // Exclude planner paths and actor risk decals: they encode simulation
    // ground truth and are not part of a real forward camera image.
    const hidden = [ego.group, world.ribbonMesh, ...(world.candidateFanLines || []),
      ...obstacles.map(actor => actor.riskDecal)].filter(Boolean);
    const visibility = hidden.map(item => item.visible);
    const previousTarget = world.renderer.getRenderTarget();
    try {
      hidden.forEach(item => { item.visible = false; });
      world.renderer.setRenderTarget(this.target);
      world.renderer.render(world.scene, this.camera);
      world.renderer.readRenderTargetPixels(this.target, 0, 0, this.frameWidth, this.frameHeight, this.pixels);
    } finally {
      world.renderer.setRenderTarget(previousTarget);
      hidden.forEach((item, index) => { item.visible = visibility[index]; });
    }
    const image = this.imageData;
    const rowBytes = this.frameWidth * 4;
    for (let y = 0; y < this.frameHeight; y += 1) {
      const start = (this.frameHeight - 1 - y) * rowBytes;
      image.data.set(this.pixels.subarray(start, start + rowBytes), y * rowBytes);
    }
    this.frameContext.putImageData(image, 0, 0);
  }

  requestDetection(ego, world, obstacles, frameReady = false) {
    if (this.pending || !world || performance.now() - this.lastCapture < this.detectionInterval) return;
    this.pending = true;
    const generation = this.generation;
    try {
      if (!frameReady) this.captureFrame(ego, world, obstacles);
      const frameTime = performance.now();
      this.lastCapture = frameTime;
      // Chrome can defer toBlob callbacks for over a second when the page is
      // busy rendering. Encode this small frame immediately so inference starts
      // without waiting for an idle callback.
      const encoded = this.frameCanvas.toDataURL('image/jpeg', 0.82).split(',')[1];
      const binary = atob(encoded);
      const bytes = new Uint8Array(binary.length);
      for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
      const blob = new Blob([bytes], { type: 'image/jpeg' });
      const encodedAt = performance.now();
      (async () => {
        const controller = new AbortController();
        // Loading both models for the first request can take longer on a
        // memory-constrained CPU; later requests reuse the loaded models.
        const timeout = setTimeout(() => controller.abort(), 60000);
        try {
          const response = await fetch('/api/perception/detect', {
            method: 'POST', headers: { 'Content-Type': 'image/jpeg' }, body: blob,
            signal: controller.signal
          });
          if (!response.ok) throw new Error('YOLO unavailable (HTTP ' + response.status + ')');
          const result = await response.json();
          this.lastTiming = {encode: encodedAt - frameTime, network: performance.now() - encodedAt};
          if (generation !== this.generation) return;
          this.detectionFrameTime = frameTime;
          this.lastInferenceMs = performance.now() - frameTime;
          this.detections = this.lastInferenceMs <= this.maxDetectionAge ? result.detections.map(item => ({
            name: item.name, confidence: item.confidence, box: item.box
          })) : [];
          this.status = this.lastInferenceMs > this.maxDetectionAge
            ? 'YOLO slow (' + Math.round(this.lastInferenceMs) + ' ms)'
            : result.trained_for_project
              ? 'YOLOv8 fine-tuned (experimental)'
              : 'YOLOv8 pretrained COCO';
        } catch (error) {
          if (generation === this.generation) {
            this.detections = [];
            this.status = 'YOLO unavailable';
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
    }
  }

  render(egoVehicle, obstacles, activeState, weather = 'DAY', world = null) {
    try {
      if (world) {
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
    const sx = this.width / this.frameWidth;
    const sy = this.height / this.frameHeight;
    ctx.font = 'bold 10px monospace';
    for (const detection of this.detections) {
      const [x1, y1, x2, y2] = detection.box;
      const x = x1 * sx, y = y1 * sy, w = (x2 - x1) * sx, h = (y2 - y1) * sy;
      ctx.strokeStyle = '#00ff88';
      ctx.lineWidth = 2;
      ctx.strokeRect(x, y, w, h);
      ctx.fillStyle = '#00ff88';
      ctx.fillText(this.formatName(detection.name) + ' ' + (100 * detection.confidence).toFixed(0) + '%',
        x + 2, Math.max(12, y - 4));
    }
    ctx.fillStyle = '#00f0ff';
    const ageLabel = this.detections.length ? ' | boxes ' + Math.round(age) + ' ms old' : '';
    ctx.fillText(this.status + ageLabel, 8, 14);
    return this.detections;
  }
}
