"""Install the blank site in the existing QNAP data volume and start it."""
import io
import json
import os
import sys
from pathlib import Path
from urllib.request import Request, urlopen
from zipfile import ZipFile

root = Path("/data/clean-site")
root.mkdir(parents=True, exist_ok=True)
headers = {"User-Agent": "Speedcamera-QNAP/2"}
try:
    with urlopen(Request("https://api.github.com/repos/geelbusje/Speedcamera/commits/main", headers=headers), timeout=20) as response:
        commit = json.load(response)["sha"]
    with urlopen(Request("https://codeload.github.com/geelbusje/Speedcamera/zip/" + commit, headers=headers), timeout=60) as response:
        payload = response.read(20 * 1024 * 1024 + 1)
    if len(payload) > 20 * 1024 * 1024:
        raise ValueError("GitHub-archief is te groot")
    with ZipFile(io.BytesIO(payload)) as archive:
        staged = {}
        for name in ("server.py", "index.html", "app.js"):
            member = next(path for path in archive.namelist() if path.endswith("/clean-site/" + name))
            staged[name] = archive.read(member)
    for name, content in staged.items():
        temp = root / (name + ".update")
        temp.write_bytes(content)
        os.replace(temp, root / name)
    (root / "version.json").write_text(json.dumps({"commit": commit}), encoding="utf-8")
except Exception as error:
    print("GitHub niet bereikbaar: " + str(error), flush=True)
    if not (root / "server.py").is_file():
        raise
os.environ["SITE_DIR"] = str(root)
os.execv(sys.executable, [sys.executable, str(root / "server.py")])
