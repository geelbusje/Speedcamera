"""Bootstrap the optional uploader independently of the website and scanner."""
import json
import os
import sys
from pathlib import Path
from urllib.request import Request, urlopen

root = Path(os.environ.get('DATA_DIR', '/data')) / 'youtube-app'
root.mkdir(parents=True, exist_ok=True)
headers = {'User-Agent': 'Speedcamera-YouTube/1'}
try:
    with urlopen(Request('https://api.github.com/repos/geelbusje/Speedcamera/commits/main', headers=headers), timeout=20) as response:
        commit = json.load(response)['sha']
    with urlopen(Request(f'https://raw.githubusercontent.com/geelbusje/Speedcamera/{commit}/youtube_upload.py', headers=headers), timeout=30) as response:
        content = response.read(1024 * 1024 + 1)
    if not content or len(content) > 1024 * 1024:
        raise ValueError('Ongeldig uploadprogramma')
    compile(content, 'youtube_upload.py', 'exec')
    temporary = root / 'youtube_upload.py.update'
    temporary.write_bytes(content)
    os.replace(temporary, root / 'youtube_upload.py')
except Exception as error:
    print('YouTube-update niet beschikbaar (' + type(error).__name__ + '); bestaande kopie wordt gebruikt.', flush=True)
    if not (root / 'youtube_upload.py').is_file():
        raise
os.execv(sys.executable, [sys.executable, str(root / 'youtube_upload.py')])
