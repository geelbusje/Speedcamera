"""Start the NAS release using only the verified local bundle mounted at /offline."""
import hashlib
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

bundle = Path(__file__).resolve().parent
root = Path(os.getenv('DATA_DIR', '/data'))
root.mkdir(parents=True, exist_ok=True)
if sys.version_info[:2] != (3, 12) or platform.machine().lower() not in ('x86_64', 'amd64'):
    raise SystemExit('Dit lokale pakket vereist Python 3.12 op Linux x86_64.')
manifest_bytes = (bundle / 'manifest.json').read_bytes()
manifest = json.loads(manifest_bytes)
for name, expected in manifest.items():
    file = bundle / name
    if hashlib.sha256(file.read_bytes()).hexdigest() != expected:
        raise SystemExit('Integriteitscontrole mislukt: ' + name)
release_id = hashlib.sha256(manifest_bytes).hexdigest()[:16]
release = root / 'offline-releases' / release_id
release.mkdir(parents=True, exist_ok=True)
lib = root / 'offline-lib-py312-v1'
models = root / 'offline-model-v1'
models.mkdir(exist_ok=True)
ready = lib / 'offline-ready.json'
if not ready.exists():
    subprocess.run([sys.executable, '-m', 'pip', '--disable-pip-version-check', 'install',
                    '--no-index', '--no-cache-dir', '--only-binary=:all:', '--upgrade',
                    '--find-links', str(bundle / 'wheels-linux-x64'), '--target', str(lib),
                    '-r', str(bundle / 'requirements.lock')], check=True)
for source in (bundle / 'model').iterdir():
    target = models / source.name
    if not target.exists() or hashlib.sha256(target.read_bytes()).hexdigest() != manifest['model/' + source.name]:
        temporary = target.with_suffix(target.suffix + '.part')
        shutil.copyfile(source, temporary)
        temporary.replace(target)
for source in (bundle / 'app').iterdir():
    shutil.copyfile(source, release / source.name)
environment = {**os.environ, 'PYTHONPATH': str(lib), 'OFFLINE': '1',
               'DATA_DIR': str(root), 'LIB_DIR': str(lib), 'MODEL_DIR': str(models)}
# Model construction and inference detect missing libraries/corrupt models before serving.
check = '''import av, cv2, numpy, PIL, nas
from PIL import Image
r=nas.VehicleRecognition()
assert r.night_net is not None, 'Nachtmodel ontbreekt'
r.traffic(Image.new('RGB',(800,600),(180,180,180)), [[100,320],[350,320]], nas.LightMode(), 0)
r.traffic(Image.new('RGB',(800,600)), [[100,320],[350,320]], nas.LightMode(), 0)
print('Offline gereed:', av.__version__, cv2.__version__, numpy.__version__, PIL.__version__)
'''
subprocess.run([sys.executable, '-c', check], cwd=release, env=environment, check=True)
ready.write_text(json.dumps({'models': True, 'runtime': True}), encoding='utf-8')
# Back up the database before the first start of this release; photos stay in place.
backup = root / 'offline-backups' / release_id
if not backup.exists():
    backup.mkdir(parents=True)
    database = root / 'foto-index.sqlite'
    if database.exists():
        with sqlite3.connect(database) as source, sqlite3.connect(backup / database.name) as target:
            source.backup(target)
    for name in ('metingen.json', 'kanaal.txt'):
        if (root / name).exists():
            shutil.copyfile(root / name, backup / name)
    (backup / 'created.txt').write_text(datetime.now(timezone.utc).isoformat())
os.execve(sys.executable, [sys.executable, str(release / 'nas.py')], environment)
