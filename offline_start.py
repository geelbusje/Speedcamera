"""Start the website on this computer using installed local dependencies only."""
import hashlib
import os
from pathlib import Path
import secrets
import sys
import threading
import webbrowser


def main():
    root = Path(__file__).resolve().parent / 'data'
    root.mkdir(exist_ok=True)
    sys.path.insert(0, str(root / 'lib'))
    try:
        import av
        from PIL import Image
        import cv2
        from zoneinfo import ZoneInfo
        ZoneInfo('Europe/Amsterdam')
    except (ImportError, KeyError) as error:
        print(f'Lokale software ontbreekt: {error}. Zie OFFLINE-VIDEO.md. Er wordt niets gedownload.')
        return 1
    key_path = root / 'offline-access.txt'
    if not key_path.exists():
        key_path.write_text(secrets.token_urlsafe(32), encoding='utf-8')
    key = key_path.read_text(encoding='utf-8').strip()
    os.environ.update(DATA_DIR=str(root), OFFLINE='1', SITE_ADDRESS='localhost:8765',
                      GALLERY_NETWORK='127.0.0.0/8', BIND_ADDRESS='127.0.0.1',
                      ACCESS_HASH=hashlib.sha256(key.encode()).hexdigest())
    import nas
    timer = threading.Timer(1, webbrowser.open, args=('http://localhost:8765/#' + key,))
    timer.daemon = True
    timer.start()
    print('Straatmeter offline: http://localhost:8765 — opslag:', root)
    nas.main()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
