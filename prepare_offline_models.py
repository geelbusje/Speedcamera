"""One-time preparation only; runtime never calls this network-enabled script."""
import hashlib
import json
from pathlib import Path
from urllib.request import urlopen

root = Path(__file__).resolve().parent / 'offline-bundle'
models = root / 'model'
models.mkdir(parents=True, exist_ok=True)
sources = {
    'deploy.prototxt': 'https://raw.githubusercontent.com/chuanqi305/MobileNet-SSD/master/deploy.prototxt',
    'mobilenet_iter_73000.caffemodel': 'https://raw.githubusercontent.com/chuanqi305/MobileNet-SSD/master/mobilenet_iter_73000.caffemodel',
    'yolox_tiny.onnx': 'https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_tiny.onnx',
}
manifest = {}
for name, url in sources.items():
    path = models / name
    if not path.exists():
        temporary = path.with_suffix(path.suffix + '.part')
        with urlopen(url, timeout=60) as response, temporary.open('wb') as output:
            while block := response.read(1024 * 1024):
                output.write(block)
        temporary.replace(path)
    manifest[name] = dict(source=url, bytes=path.stat().st_size,
                          sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    print(name, manifest[name]['bytes'], 'bytes')
(root / 'model-manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
