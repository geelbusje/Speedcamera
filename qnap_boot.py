"""Start the QNAP site from GitHub, with the last installed copy as fallback."""
import io
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.request import Request, urlopen
from zipfile import ZipFile

APP = Path("/data/app")
FILES = ("nas.py", "nas.html", "hub_address.py", "offline_video.py")
HEADERS = {"User-Agent": "Speedcamera-QNAP/2"}


def install():
    with urlopen(Request("https://api.github.com/repos/geelbusje/Speedcamera/commits/main", headers=HEADERS), timeout=20) as response:
        commit = json.load(response)["sha"]
    with urlopen(Request("https://codeload.github.com/geelbusje/Speedcamera/zip/" + commit, headers=HEADERS), timeout=60) as response:
        archive = response.read(20 * 1024 * 1024 + 1)
    if len(archive) > 20 * 1024 * 1024:
        raise ValueError("GitHub-archief is te groot")
    with ZipFile(io.BytesIO(archive)) as package:
        names = {name: next(n for n in package.namelist() if n.endswith("/" + name)) for name in FILES}
        staged = {name: package.read(path) for name, path in names.items()}
    APP.mkdir(parents=True, exist_ok=True)
    for name, content in staged.items():
        temporary = APP / (name + ".update")
        temporary.write_bytes(content)
        os.replace(temporary, APP / name)
    (APP / "REVISION").write_text(commit, encoding="ascii")


if __name__ == "__main__":
    try:
        install()
    except Exception as error:
        print("GitHub niet bereikbaar; bestaande installatie: " + str(error), flush=True)
        if not (APP / "nas.py").is_file():
            raise
    subprocess.check_call([sys.executable, "-m", "pip", "install", "--no-cache-dir", "av==16.0.1", "numpy", "Pillow>=11.3,<13", "opencv-python-headless==4.12.0.88", "tzdata"])
    os.execv(sys.executable, [sys.executable, str(APP / "nas.py")])
