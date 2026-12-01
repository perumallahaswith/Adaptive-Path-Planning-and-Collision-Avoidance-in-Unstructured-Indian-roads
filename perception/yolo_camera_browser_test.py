"""Check the live browser camera against the local fine-tuned YOLO endpoint.

Start ``uvicorn server.bridge_server:app --port 8000`` from the project virtual
environment before running this test.
"""

import asyncio
import json
import shutil
import subprocess
import tempfile
import urllib.request

import websockets


CHROME = r'C:\Program Files\Google\Chrome\Application\chrome.exe'


async def main():
    profile = tempfile.mkdtemp(prefix='sih_yolo_verify_')
    port = 9233
    chrome = subprocess.Popen([
        CHROME, '--headless=new', f'--remote-debugging-port={port}',
        '--disable-gpu', '--no-first-run', '--no-default-browser-check',
        '--user-data-dir=' + profile, 'http://127.0.0.1:8000/simulator/index.html',
    ])
    try:
        socket_url = None
        for _ in range(60):
            try:
                targets = json.loads(urllib.request.urlopen(f'http://127.0.0.1:{port}/json', timeout=1).read())
                socket_url = next((t['webSocketDebuggerUrl'] for t in targets if t.get('type') == 'page' and 'simulator' in t.get('url', '')), None)
                if socket_url:
                    break
            except OSError:
                pass
            await asyncio.sleep(0.25)
        if not socket_url:
            raise RuntimeError('Could not attach to the simulator')
        async with websockets.connect(socket_url, max_size=20 * 1024 * 1024) as ws:
            serial = 0

            async def evaluate(expression):
                nonlocal serial
                serial += 1
                await ws.send(json.dumps({'id': serial, 'method': 'Runtime.evaluate',
                                          'params': {'expression': expression, 'returnByValue': True}}))
                while True:
                    result = json.loads(await ws.recv())
                    if result.get('id') == serial:
                        reply = result.get('result', {})
                        if 'exceptionDetails' in reply:
                            raise RuntimeError(str(reply['exceptionDetails']))
                        return reply.get('result', {}).get('value')

            for _ in range(80):
                if await evaluate("typeof cvHUD !== 'undefined' && !!cvHUD && !!window.brain"):
                    break
                await asyncio.sleep(0.25)
            else:
                raise RuntimeError('Simulator did not initialize')
            await evaluate("""(() => {
              isPaused = true;
              obstacleManager.clear();
              world.setWeather('DAY');
              egoVehicle.setPosition(-1.85, 0, 0, 0, 0);
              obstacleManager.createPothole(1, -1.85, 10.2, 0.9);
              cvHUD.reset();
            })()""")
            # Pausing also pauses the animation-loop capture. Wait for any
            # previous request to finish, then explicitly capture this scene.
            for _ in range(120):
                if not await evaluate('cvHUD.pending'):
                    break
                await asyncio.sleep(0.5)
            else:
                raise RuntimeError('Previous camera request did not finish')
            await evaluate('cvHUD.requestDetection(egoVehicle, world, obstacleManager.obstacles)')
            for _ in range(1200):
                result = await evaluate("({status: cvHUD.status, detections: cvHUD.detections, pending: cvHUD.pending, latencyMs: cvHUD.lastInferenceMs, timing: cvHUD.lastTiming})")
                if result['status'] == 'YOLOv8 fine-tuned (experimental)' and result['detections']:
                    break
                if not result['pending']:
                    await evaluate('cvHUD.requestDetection(egoVehicle, world, obstacleManager.obstacles)')
                await asyncio.sleep(0.05)
            else:
                raise RuntimeError(f"Fine-tuned detector did not respond: {result}")
            print(json.dumps(result, indent=2))
            if not any(item['name'] == 'pothole' for item in result['detections']):
                raise AssertionError('No pothole was detected in the rendered camera frame')
            drawn = await evaluate("""(() => {
              cvHUD.render(egoVehicle, obstacleManager.obstacles, '', 'DAY', world);
              const p = cvHUD.ctx.getImageData(0, 0, cvHUD.width, cvHUD.height).data;
              for (let i = 0; i < p.length; i += 4) {
                if (p[i] === 0 && p[i + 1] === 255 && p[i + 2] === 136) return true;
              }
              return false;
            })()""")
            if not drawn:
                raise AssertionError('Detection box was not drawn on the camera display')

            for _ in range(120):
                if not await evaluate('cvHUD.pending'):
                    break
                await asyncio.sleep(0.1)
            await evaluate("""(() => {
              obstacleManager.clear();
              obstacleManager.createAutoRickshaw(1, -1.85, 10.2, 0, 0);
              cvHUD.reset();
            })()""")
            for _ in range(200):
                auto = await evaluate("({pending: cvHUD.pending, detections: cvHUD.detections})")
                if any(item['name'] == 'autorickshaw' for item in auto['detections']):
                    break
                if not auto['pending']:
                    await evaluate('cvHUD.requestDetection(egoVehicle, world, obstacleManager.obstacles)')
                await asyncio.sleep(0.05)
            else:
                raise AssertionError(f'No auto-rickshaw detection appeared: {auto}')
            print('PASS: auto-rickshaw class detected')

            await evaluate("""(() => {
              activeScenarioData = null;
              egoVehicle.setPosition(-1.85, 0, 0, 3, 0);
              isPaused = false;
            })()""")
            for _ in range(100):
                live_label = await evaluate("""({moving: egoVehicle.z > 0,
                  visible: document.getElementById('detected-agents-list')?.innerText || ''})""")
                if live_label['moving'] and 'Auto-rickshaw' in live_label['visible']:
                    break
                await asyncio.sleep(0.05)
            else:
                raise AssertionError(f'Live detection label did not update: {live_label}')
            print('PASS: detection label updates while the simulation moves')

            # Hold inference pending while the simulation runs: the visible
            # camera frame must continue updating instead of waiting for YOLO.
            for _ in range(120):
                if not await evaluate('cvHUD.pending'):
                    break
                await asyncio.sleep(0.1)
            await evaluate("""(() => {
              window.savedTestFetch = window.fetch;
              window.cameraTestErrors = [];
              window.addEventListener('error', event => window.cameraTestErrors.push(event.message));
              window.originalCameraCapture = cvHUD.captureFrame.bind(cvHUD);
              window.cameraFrameCount = 0;
              cvHUD.captureFrame = (...args) => {
                window.cameraFrameCount += 1;
                return window.originalCameraCapture(...args);
              };
              activeScenarioData = null;
              obstacleManager.clear();
              egoVehicle.setPosition(-1.85, 0, 0, 6, 0);
              window.fetch = (...args) => new Promise((resolve, reject) =>
                setTimeout(() => window.savedTestFetch(...args).then(resolve, reject), 1200));
              isPaused = false;
            })()""")
            for _ in range(80):
                if await evaluate('cvHUD.pending'):
                    break
                await asyncio.sleep(0.05)
            else:
                raise AssertionError('No inference request started')
            await evaluate("window.firstCameraFrame = cvHUD.frameCanvas.toDataURL(); window.firstEgoZ = egoVehicle.z; window.firstFrameCount = window.cameraFrameCount")
            await asyncio.sleep(0.6)
            live = await evaluate("""({pending: cvHUD.pending,
              changed: window.firstCameraFrame !== cvHUD.frameCanvas.toDataURL(),
              advanced: egoVehicle.z > window.firstEgoZ,
              frames: window.cameraFrameCount - window.firstFrameCount,
              paused: isPaused, z: egoVehicle.z, speed: egoVehicle.speed,
              errors: window.cameraTestErrors, frameDelay: performance.now() - lastTime})""")
            if not live['pending'] or not live['changed'] or not live['advanced'] or live['frames'] < 2:
                raise AssertionError(f'Camera did not stay live during inference: {live}')
            stale_cleared = await evaluate("""(() => {
              cvHUD.detectionFrameTime = performance.now() - cvHUD.maxDetectionAge - 100;
              cvHUD.detections = [{name:'test', confidence:1, box:[1,1,10,10]}];
              cvHUD.render(egoVehicle, obstacleManager.obstacles, '', 'DAY', world);
              return cvHUD.detections.length === 0;
            })()""")
            if not stale_cleared:
                raise AssertionError('Stale detection boxes were retained')
            print(f"PASS: camera updated {live['frames']} frames during delayed inference; stale boxes expire")
    finally:
        chrome.kill()
        chrome.wait(timeout=10)
        shutil.rmtree(profile, ignore_errors=True)


if __name__ == '__main__':
    asyncio.run(main())
