"""Build local NAS deployment files; no downloads or remote mutations."""
import hashlib
import json
import re
import shutil
from pathlib import Path

root = Path(__file__).resolve().parent
bundle = root / 'offline-bundle'
app = bundle / 'app'
app.mkdir(exist_ok=True)
for name in ('nas.py', 'nas.html', 'offline_video.py', 'hub_address.py'):
    shutil.copyfile(root / name, app / name)
files = [bundle / 'requirements.lock', bundle / 'install_nas.py']
for directory in ('app', 'model', 'wheels-linux-x64'):
    files.extend(p for p in (bundle / directory).iterdir() if p.is_file())
manifest = {p.relative_to(bundle).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(files)}
(bundle / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
for suffix in ('', '-host'):
    compose = (root / f'straatmeter{suffix}.yml').read_text(encoding='utf-8')
    compose = compose.replace('      - opslag:/data',
        '      - opslag:/data\n      - /share/Public/straatmeter-offline-update:/offline:ro')
    compose = compose.replace('      PYTHONUNBUFFERED:', '      OFFLINE: "1"\n      PYTHONUNBUFFERED:')
    compose = re.sub(r'    command:.*?\nvolumes:',
                     '    command: ["python", "/offline/install_nas.py"]\nvolumes:', compose, flags=re.S)
    (root / f'straatmeter-offline{suffix}.yml').write_text(compose, encoding='utf-8')
print('Offline bundle gereed:', len(files), 'bestanden, inclusief gecontroleerde modellen en Linux-wheels.')
