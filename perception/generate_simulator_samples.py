"""Generate isolated synthetic camera samples with projected 3D box labels.

Requires the simulator server on port 8000, Chrome and the Python websockets
package. These synthetic labels are used only for training/evaluation; live
inference never uses actor locations. The simulation is paused while sampling.
"""

import argparse
import asyncio
import base64
import json
import shutil
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CHROME = r'C:\Program Files\Google\Chrome\Application\chrome.exe'


async def main():
    import websockets

    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=ROOT / 'datasets/perception_sources/simulator')
    parser.add_argument('--port', type=int, default=9232)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(f'Refusing to overwrite {args.output}')
    args.output.mkdir(parents=True)
    profile = tempfile.mkdtemp(prefix='sih_yolo_frames_')
    chrome = subprocess.Popen([
        CHROME, '--headless=new', f'--remote-debugging-port={args.port}',
        '--disable-gpu', '--no-first-run', '--no-default-browser-check',
        '--user-data-dir=' + profile,
        'http://127.0.0.1:8000/simulator/index.html?perception-training=' + str(int(time.time())),
    ])
    try:
        socket_url = None
        for _ in range(40):
            try:
                targets = json.loads(urllib.request.urlopen(f'http://127.0.0.1:{args.port}/json', timeout=1).read())
                socket_url = next((target['webSocketDebuggerUrl'] for target in targets if target.get('type') == 'page' and 'simulator' in target.get('url', '')), None)
                if socket_url:
                    break
            except Exception:
                pass
            await asyncio.sleep(0.25)
        if not socket_url:
            raise RuntimeError('Could not connect to simulator in Chrome')
        async with websockets.connect(socket_url, max_size=20 * 1024 * 1024) as ws:
            serial = 0

            async def evaluate(expression):
                nonlocal serial
                serial += 1
                await ws.send(json.dumps({'id': serial, 'method': 'Runtime.evaluate', 'params': {'expression': expression, 'returnByValue': True}}))
                while True:
                    result = json.loads(await ws.recv())
                    if result.get('id') == serial:
                        reply = result.get('result', {})
                        if 'exceptionDetails' in reply:
                            raise RuntimeError(str(reply['exceptionDetails']))
                        return reply.get('result', {}).get('value')

            for _ in range(60):
                await asyncio.sleep(0.25)
                if await evaluate("typeof window.brain !== 'undefined' && typeof cvHUD !== 'undefined' && !!cvHUD"):
                    break
            else:
                raise RuntimeError('Simulator was not initialized')

            for split, count in [('train', 12), ('val', 3), ('test', 3)]:
                image_dir = args.output / 'images' / split
                label_dir = args.output / 'labels' / split
                image_dir.mkdir(parents=True)
                label_dir.mkdir(parents=True)
                for class_id in range(6):
                    for index in range(count):
                        # Different distance and lateral offsets per split.
                        sequence = index * 3 + {'train': 0, 'val': 1, 'test': 2}[split]
                        expr = """(() => {
                          isPaused = true;
                          obstacleManager.clear();
                          world.setWeather('DAY');
                          egoVehicle.setPosition(-1.85, 0, 0, 0, 0);
                          const classId = CLASS_ID, i = SEQUENCE;
                          const x = -1.85 + ((i % 5) - 2) * 0.45;
                          const z = 7.0 + (i % 9) * 1.6;
                          let actor;
                          if (classId === 0) actor = obstacleManager.createPothole(1, x, z, 0.9);
                          if (classId === 1) actor = obstacleManager.createAutoRickshaw(1, x, z, 0, 0);
                          if (classId === 2) actor = obstacleManager.createTwoWheeler(1, x, z, 0, 0);
                          if (classId === 3) actor = obstacleManager.createCattle(1, x, z, 0);
                          if (classId === 4) actor = obstacleManager.createPushcart(1, x, z, 0);
                          if (classId === 5) actor = obstacleManager.createPedestrian(1, x, z, 0);
                          cvHUD.captureFrame(egoVehicle, world, [actor]);
                          world.scene.updateMatrixWorld(true);
                          cvHUD.camera.updateMatrixWorld(true);
                          const bounds = new THREE.Box3().setFromObject(actor.group);
                          const projected = [];
                          for (const x of [bounds.min.x, bounds.max.x]) for (const y of [bounds.min.y, bounds.max.y]) for (const z of [bounds.min.z, bounds.max.z]) {
                            const p = new THREE.Vector3(x,y,z).project(cvHUD.camera);
                            projected.push([(p.x+1)/2, (1-p.y)/2]);
                          }
                          const xs = projected.map(p => p[0]), ys = projected.map(p => p[1]);
                          const x1 = Math.max(0, Math.min(...xs)), x2 = Math.min(1, Math.max(...xs));
                          const y1 = Math.max(0, Math.min(...ys)), y2 = Math.min(1, Math.max(...ys));
                          if (!(x2 > x1 && y2 > y1)) throw new Error('Object projects outside image');
                          return {image: cvHUD.frameCanvas.toDataURL('image/jpeg', 0.9),
                            box:[(x1+x2)/2,(y1+y2)/2,x2-x1,y2-y1]};
                        })()""".replace('CLASS_ID', str(class_id)).replace('SEQUENCE', str(sequence))
                        sample = await evaluate(expr)
                        stem = f'sim_{class_id}_{index:03d}'
                        (image_dir / (stem + '.jpg')).write_bytes(base64.b64decode(sample['image'].split(',', 1)[1]))
                        box = ' '.join(f'{coordinate:.6f}' for coordinate in sample['box'])
                        (label_dir / (stem + '.txt')).write_text(f'{class_id} {box}\n', encoding='utf-8')
                print(f'{split}: {6 * count} synthetic camera frames', flush=True)
        (args.output / 'SOURCE.txt').write_text('Generated from this simulator. 3D mesh bounds projected into the camera produce approximate, possibly occluded synthetic labels.\n', encoding='utf-8')
    finally:
        chrome.kill()
        chrome.wait(timeout=10)
        shutil.rmtree(profile, ignore_errors=True)


if __name__ == '__main__':
    asyncio.run(main())
