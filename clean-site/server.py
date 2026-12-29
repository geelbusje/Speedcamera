"""QNAP site with an atomic GitHub update."""
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from urllib.request import Request, urlopen
import json
import os
import sqlite3
import shutil
import re
import sys
import threading
from datetime import datetime, timezone
from zoneinfo import ZoneInfo


def measurement_time(name):
    try:
        stamp = datetime.strptime(name[:15], "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc)
        return stamp.astimezone(ZoneInfo("Europe/Amsterdam")).strftime("%d-%m-%Y %H:%M:%S")
    except ValueError:
        return name[:15]
from urllib.parse import urlsplit, parse_qs

ROOT = Path(os.environ.get("SITE_DIR", "/site"))
API = "https://api.github.com/repos/geelbusje/Speedcamera/commits/main"
RAW = "https://raw.githubusercontent.com/geelbusje/Speedcamera/"
UPDATE_LOCK = threading.Lock()
MAX_FILE = 1024 * 1024


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def do_GET(self):
        route = urlsplit(self.path)
        if route.path in ("/gallery", "/statistics"):
            database = Path(os.environ.get("MEASUREMENT_DB", "/data/foto-index.sqlite"))
            if not database.is_file():
                return self.reply(200, {"photos": [], "total": 0} if route.path == "/gallery" else {"total": 0, "measured": 0, "hours": [], "directions": [], "bands": []})
            try:
                query = parse_qs(route.query)
                page = max(0, min(1000000, int(query.get("page", ["0"])[0])))
                with sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True, timeout=5) as db:
                    if route.path == "/gallery":
                        # Use SQLite's indexed photo names rather than scanning and
                        # sorting every JPEG in RAM on every gallery request.
                        total = db.execute("SELECT count(*) FROM photo").fetchone()[0]
                        selected = db.execute("""SELECT p.name, m.speed, m.direction
                            FROM photo p LEFT JOIN measurement m ON m.name=p.name
                            ORDER BY p.name DESC LIMIT 40 OFFSET ?""", (page * 40,)).fetchall()
                        return self.reply(200, {"total": total, "photos": [
                            {"name": name, "photo": "/vehicle-photo/" + name, "time": measurement_time(name),
                             "speed": speed, "direction": direction} for name, speed, direction in selected]})
                    total, measured, avg, low, high = db.execute(
                        "SELECT count(*), count(speed), avg(speed), min(speed), max(speed) FROM measurement").fetchone()
                    hours = db.execute("SELECT substr(name,1,11), count(*) FROM measurement GROUP BY 1 ORDER BY 1 DESC LIMIT 48").fetchall()
                    directions = db.execute("SELECT direction, count(*) FROM measurement GROUP BY direction").fetchall()
                    bands = db.execute("""SELECT count(CASE WHEN speed < 25 THEN 1 END),
                        count(CASE WHEN speed BETWEEN 25 AND 35 THEN 1 END),
                        count(CASE WHEN speed > 35 THEN 1 END) FROM measurement""").fetchone()
                    return self.reply(200, {"total": total, "measured": measured, "average": avg,
                        "minimum": low, "maximum": high, "hours": [
                        (measurement_time(hour + "0000")[:13] + ":00", count) for hour, count in reversed(hours)],
                        "directions": directions, "bands": bands})
            except (ValueError, OSError, sqlite3.Error) as error:
                return self.reply(503, {"message": "Gegevens tijdelijk niet beschikbaar: " + str(error)})
        if self.path.startswith("/vehicle-photo/"):
            name = self.path.removeprefix("/vehicle-photo/")
            if not re.fullmatch(r"\d{8}T\d{12}Z-[0-9a-f]{8}\.jpg", name):
                return self.send_error(404)
            path = Path("/data/fotos") / name
            try:
                file = path.open("rb")
            except OSError:
                return self.send_error(404)
            with file:
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(os.fstat(file.fileno()).st_size))
                self.send_header("Cache-Control", "private, max-age=300")
                self.end_headers()
                shutil.copyfileobj(file, self.wfile, length=64 * 1024)
            return
        if self.path == "/calibration":
            path = Path("/data/metingen.json")
            values = json.loads(path.read_text()) if path.exists() else {}
            return self.reply(200, {"points": values.get("1", {}).get("points"), "meters": 11.6,
                                    "preview": (ROOT / "sample.jpg").is_file()})
        if self.path == "/measurements":
            database = Path(os.environ.get("MEASUREMENT_DB", "/data/foto-index.sqlite"))
            if not database.is_file():
                return self.reply(200, {"measurements": [], "message": "Nog geen metingen beschikbaar."})
            try:
                with sqlite3.connect(f"file:{database}?mode=ro", uri=True, timeout=5) as connection:
                    rows = connection.execute(
                        "SELECT name, speed, direction FROM measurement ORDER BY name DESC LIMIT 50"
                    ).fetchall()
                return self.reply(200, {"measurements": [
                    {"time": measurement_time(row[0]), "speed": row[1], "direction": row[2],
                     "photo": "/vehicle-photo/" + row[0] if re.fullmatch(r"\d{8}T\d{12}Z-[0-9a-f]{8}\.jpg", row[0]) and (Path("/data/fotos") / row[0]).is_file() else None} for row in rows
                ]})
            except sqlite3.Error as error:
                return self.reply(503, {"measurements": [], "message": str(error)})
        if self.path == "/version":
            path = ROOT / "version.json"
            return self.reply(200, json.loads(path.read_text()) if path.exists() else {"commit": "onbekend"})
        return super().do_GET()

    def do_POST(self):
        if self.path == "/calibration":
            if self.headers.get("Origin") != "http://" + self.headers.get("Host", ""):
                return self.send_error(403)
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size < 1024:
                    raise ValueError("Ongeldige invoer")
                points = json.loads(self.rfile.read(size))["points"]
                if (len(points) != 2 or any(len(point) != 2 for point in points)
                        or any(type(value) is not int or not 20 <= value <= (780 if index == 0 else 575)
                               for point in points for index, value in enumerate(point))
                        or abs(points[0][0] - points[1][0]) < 20):
                    raise ValueError("Kies twee meetpunten op de rijbaan")
                path = Path("/data/metingen.json")
                values = json.loads(path.read_text()) if path.exists() else {}
                values["1"] = {"points": points, "meters": 11.6}
                temporary = path.with_suffix(".json.tmp")
                temporary.write_text(json.dumps(values), encoding="utf-8")
                os.replace(temporary, path)
                return self.reply(200, {"message": "Meetpunten opgeslagen: A-B = 11,6 meter."})
            except (ValueError, KeyError, TypeError, OSError) as error:
                return self.reply(400, {"message": str(error)})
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
            files = {}
            for name in ("index.html", "app.js", "server.py"):
                request = Request(f"{RAW}{commit}/clean-site/{name}", headers=headers)
                with urlopen(request, timeout=30) as response:
                    files[name] = response.read(MAX_FILE + 1)
                if len(files[name]) > MAX_FILE:
                    raise ValueError(name + " is te groot")
            if not files["index.html"].lower().startswith(b"<!doctype html>"):
                raise ValueError("Ongeldige website op GitHub")
            ROOT.mkdir(parents=True, exist_ok=True)
            for name, content in files.items():
                temporary = ROOT / (name + ".update")
                temporary.write_bytes(content)
                os.replace(temporary, ROOT / name)
            (ROOT / "version.json").write_text(json.dumps({"commit": commit}), encoding="utf-8")
            self.reply(200, {"message": "Website bijgewerkt vanaf GitHub.", "commit": commit})
            threading.Timer(1, lambda: os.execv(sys.executable, [sys.executable, str(ROOT / "server.py")])).start()
            return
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

