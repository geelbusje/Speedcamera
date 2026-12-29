"""Start the QNAP site from GitHub, with the last installed copy as fallback."""
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.request import Request, urlopen

APP = Path("/data/app")
FILES = ("nas.py", "nas.html", "hub_address.py", "offline_video.py")
HEADERS = {"User-Agent": "Speedcamera-QNAP/2"}


def install():
    with urlopen(Request("https://api.github.com/repos/geelbusje/Speedcamera/commits/main", headers=HEADERS), timeout=20) as response:
        commit = json.load(response)["sha"]
    staged = {}
    for name in FILES:
        url = f"https://raw.githubusercontent.com/geelbusje/Speedcamera/{commit}/{name}"
        with urlopen(Request(url, headers=HEADERS), timeout=30) as response:
            content = response.read(1024 * 1024 + 1)
        if not content or len(content) > 1024 * 1024:
            raise ValueError(f"GitHub-bestand ongeldig: {name}")
        if name.endswith('.py'):
            compile(content, name, 'exec')
        staged[name] = content
    APP.mkdir(parents=True, exist_ok=True)
    for name, content in staged.items():
        temporary = APP / (name + f".{os.getpid()}.update")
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
    for name in FILES:
        if name.endswith(".py"):
            compile((APP / name).read_bytes(), str(APP / name), "exec")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "--no-cache-dir", "av==16.0.1", "numpy", "Pillow>=11.3,<13", "opencv-python-headless==4.12.0.88", "tzdata"])
    os.execv(sys.executable, [sys.executable, str(APP / "nas.py")])

