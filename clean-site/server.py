"""QNAP site with an atomic GitHub update."""
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from urllib.request import Request, urlopen
from zipfile import ZipFile
import io
import json
import os
import threading

ROOT = Path(os.environ.get("SITE_DIR", "/site"))
API = "https://api.github.com/repos/geelbusje/Speedcamera/commits/main"
ARCHIVE = "https://codeload.github.com/geelbusje/Speedcamera/zip/"
UPDATE_LOCK = threading.Lock()
MAX_ARCHIVE = 20 * 1024 * 1024


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def do_GET(self):
        if self.path == "/version":
            path = ROOT / "version.json"
            return self.reply(200, json.loads(path.read_text()) if path.exists() else {"commit": "onbekend"})
        return super().do_GET()

    def do_POST(self):
        if self.path != "/github-update":
            return self.send_error(404)
        origin = self.headers.get("Origin")
        host = self.headers.get("Host")
        if not origin or origin != "http://" + host:
            return self.send_error(403)
        if not UPDATE_LOCK.acquire(blocking=False):
            return self.reply(409, {"message": "Er loopt al een update."})
        try:
            headers = {"User-Agent": "Speedcamera-QNAP/2"}
            with urlopen(Request(API, headers=headers), timeout=20) as response:
                commit = json.load(response)["sha"]
            request = Request(ARCHIVE + commit, headers=headers)
            with urlopen(request, timeout=45) as response:
                payload = response.read(MAX_ARCHIVE + 1)
            if len(payload) > MAX_ARCHIVE:
                raise ValueError("GitHub-archief is te groot")
            with ZipFile(io.BytesIO(payload)) as archive:
                names = {file: next((n for n in archive.namelist() if n.endswith("/clean-site/" + file)), None)
                         for file in ("index.html", "app.js", "server.py")}
                if not all(names.values()):
                    raise ValueError("Sitebestanden ontbreken op GitHub")
                files = {file: archive.read(path) for file, path in names.items()}
                page = files["index.html"]
                if not page.lower().startswith(b"<!doctype html>"):
                    raise ValueError("Ongeldige website in GitHub-archief")
            ROOT.mkdir(parents=True, exist_ok=True)
            for name, content in files.items():
                temporary = ROOT / (name + ".update")
                temporary.write_bytes(content)
                os.replace(temporary, ROOT / name)
            (ROOT / "version.json").write_text(json.dumps({"commit": commit}), encoding="utf-8")
            return self.reply(200, {"message": "Website bijgewerkt vanaf GitHub.", "commit": commit})
        except Exception as error:
            return self.reply(502, {"message": f"Update mislukt: {error}"})
        finally:
            UPDATE_LOCK.release()

    def reply(self, code, value):
        data = json.dumps(value).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8765), Handler).serve_forever()
