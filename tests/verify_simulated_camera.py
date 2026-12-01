"""Verify the browser-side YOLO camera wiring with a deterministic API response.

Run a local server on port 8000 first. This check does not require model
weights; ``verify_yolo_perception.py`` covers the real inference endpoint.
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
    profile = tempfile.mkdtemp(prefix='sih_camera_ui_')
    port = 9233
    chrome = subprocess.Popen([
        CHROME, '--headless=new', f'--remote-debugging-port={port}', '--disable-gpu',
        '--no-first-run', '--no-default-browser-check', '--user-data-dir=' + profile,
        'http://127.0.0.1:8000/simulator/index.html',
    ])
    try:
        socket_url = None
        for _ in range(60):
            try:
                targets = json.loads(urllib.request.urlopen(
                    f'http://127.0.0.1:{port}/json', timeout=1).read()
                )
                socket_url = next((target['webSocketDebuggerUrl'] for target in targets
                                   if target.get('type') == 'page' and 'simulator' in target.get('url', '')), None)
                if socket_url:
                    break
            except OSError:
                pass
            await asyncio.sleep(0.25)
        if not socket_url:
            raise RuntimeError('Could not attach to the simulator')

        async with websockets.connect(socket_url, max_size=20 * 1024 * 1024) as ws:
            sequence = 0

            async def evaluate(expression):
                nonlocal sequence
                sequence += 1
                await ws.send(json.dumps({
                    'id': sequence, 'method': 'Runtime.evaluate',
                    'params': {'expression': expression, 'returnByValue': True},
                }))
                while True:
                    response = json.loads(await ws.recv())
                    if response.get('id') == sequence:
                        result = response.get('result', {})
                        if 'exceptionDetails' in result:
                            raise RuntimeError(str(result['exceptionDetails']))
                        return result.get('result', {}).get('value')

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
              egoVehicle.setPosition(-1.85, 0, 0, 3, 0);
              obstacleManager.createPothole(1, -1.85, 18, 0.9);
              window.cameraFetches = [];
              window.realCameraFetch = window.fetch;
              window.fetch = (url, options) => {
                if (!String(url).includes('/api/perception/detect')) return window.realCameraFetch(url, options);
                window.cameraFetches.push(options?.body?.type || 'missing-body');
                return Promise.resolve({ok: true, json: () => Promise.resolve({
                  trained_for_project: true,
                  detections: [{name: 'pothole', confidence: 0.91, box: [70, 45, 220, 150]}]
                })});
              };
              cvHUD.reset();
              cvHUD.detectionInterval = 0;
              isPaused = false;
            })()""")

            for _ in range(100):
                state = await evaluate("""({
                  status: cvHUD.status,
                  boxes: cvHUD.detections.length,
                  calls: window.cameraFetches,
                  label: document.getElementById('detected-agents-list').innerText,
                  count: document.getElementById('cv-obj-count').innerText
                })""")
                if state['boxes'] == 1 and state['calls'] and 'Pothole' in state['label']:
                    break
                await asyncio.sleep(0.05)
            else:
                raise AssertionError(f'Camera UI did not show the YOLO response: {state}')

            if state['status'] != 'YOLOv8 fine-tuned (experimental)' or state['count'] != '1':
                raise AssertionError(f'Unexpected camera UI state: {state}')
            if state['calls'][0] != 'image/jpeg':
                raise AssertionError(f'Camera did not send a JPEG frame: {state}')
            print('PASS: camera sends JPEG pixels to the local endpoint')
            print('PASS: fine-tuned status, detection count, and confidence label update')
    finally:
        chrome.kill()
        chrome.wait(timeout=10)
        shutil.rmtree(profile, ignore_errors=True)


if __name__ == '__main__':
    asyncio.run(main())
