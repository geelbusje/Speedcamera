import hashlib
import io
import json
import math
import os
import queue
import re
import secrets
import sqlite3
import subprocess
import shlex
import sys
import threading
import time
import zipfile
from collections import deque
from dataclasses import dataclass
from functools import lru_cache
from datetime import datetime, timezone
from ipaddress import ip_address, ip_network
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit
from urllib.request import urlopen
from offline_video import VideoImport, filename_time, clear_old_measurements_once, REBUILD_MIGRATION

PAGE = None  # Embedded by buildnas.py
ROOT = Path(os.environ.get("DATA_DIR", "/data"))
OFFLINE = os.environ.get("OFFLINE", "1") != "0"
ADDRESS = os.environ.get("SITE_ADDRESS", "192.168.68.122:8765")
SITE_HOSTS = {ADDRESS.lower(), "192.168.68.120:8765", "hano-nas:8765", "hano-nas.local:8765"}
PUBLIC_ORIGIN = os.getenv("PUBLIC_ORIGIN", "").rstrip("/").lower()
PUBLIC_HOST = urlsplit(PUBLIC_ORIGIN).netloc if PUBLIC_ORIGIN.startswith("https://") else ""
from hub_address import hub_address
HUB = os.environ.get("HUB_HOST", "HANOHUB")
GALLERY_NETWORK = ip_network(os.environ.get("GALLERY_NETWORK", "192.168.68.0/24"))
DEFAULT_POINTS = [[70, 336], [723, 371]]
PHOTO_NAME = re.compile(r"\d{8}T\d{12}Z-[0-9a-f]{8}\.jpg")
LOCK = threading.Lock()
SETTINGS_LOCK = threading.Lock()
AUTH_LOCK = threading.Lock()
sessions = {}
login_attempts = {}
SESSION_SECONDS = 8 * 60 * 60
PHOTO_LIMIT = 100_000_000_000
PHOTO_PAGE_SIZE = 40
PHOTO_LOCK = threading.Lock()
COLORS = ("Onbekend", "Wit", "Zwart", "Grijs", "Zilver", "Rood", "Blauw", "Groen",
          "Geel", "Oranje", "Bruin", "Beige", "Overig")
VEHICLES = ("Onbekend", "Personenauto", "Bestelauto", "Vrachtwagen", "Bus",
            "Motorfiets", "Tractor", "Fiets", "Overig")
# Automatic photo attributes are disabled; traffic detection for timing is separate.
PHOTO_LABELS_ENABLED = False
CAPTURES = queue.Queue(maxsize=3)
GITHUB_UPDATE_COMMAND = os.environ.get("GITHUB_UPDATE_COMMAND", "").strip()
github_update = {"running": False, "started": None, "finished": None, "ok": None, "output": ""}
GITHUB_UPDATE_LOCK = threading.Lock()

def run_github_update():
    if not GITHUB_UPDATE_COMMAND:
        try:
            from urllib.request import Request
            import tempfile
            headers = {"User-Agent": "Speedcamera-QNAP/2"}
            def download(url):
                with urlopen(Request(url, headers=headers), timeout=30) as response:
                    return response.read()
            commit = json.loads(download("https://api.github.com/repos/geelbusje/Speedcamera/commits/main"))["sha"]
            if not re.fullmatch(r"[0-9a-f]{40}", commit):
                raise ValueError("Ongeldige GitHub-revisie")
            target = Path(__file__).resolve().parent
            files = ("nas.py", "nas.html", "hub_address.py", "offline_video.py")
            with tempfile.TemporaryDirectory(dir=target) as staging:
                for name in files:
                    content = download(f"https://raw.githubusercontent.com/geelbusje/Speedcamera/{commit}/{name}")
                    if not content or len(content) > 1024 * 1024:
                        raise ValueError(f"Ongeldig bestand: {name}")
                    if name.endswith(".py"):
                        compile(content, name, "exec")
                    elif b"Fotogalerij" not in content and b"gallery" not in content:
                        raise ValueError("Ongeldige galerijpagina")
                    (Path(staging) / name).write_bytes(content)
                for name in files:
                    os.replace(Path(staging) / name, target / name)
            (target / "REVISION").write_text(commit, encoding="ascii")
            with GITHUB_UPDATE_LOCK:
                github_update.update(running=False, finished=time.time(), ok=True,
                                     output="Laatste GitHub-versie geïnstalleerd. Service herstart.")
            time.sleep(1)
            os.execv(sys.executable, [sys.executable, str(target / "nas.py")])
        except Exception as error:
            with GITHUB_UPDATE_LOCK:
                github_update.update(running=False, finished=time.time(), ok=False, output=str(error))
        return
    try:
        completed = subprocess.run(shlex.split(GITHUB_UPDATE_COMMAND), capture_output=True, text=True, timeout=300, check=False)
        with GITHUB_UPDATE_LOCK:
            github_update.update(running=False, finished=time.time(), ok=completed.returncode == 0, output=(completed.stdout + "\n" + completed.stderr).strip()[-12000:] or "Geen uitvoer.")
    except Exception as error:
        with GITHUB_UPDATE_LOCK:
            github_update.update(running=False, finished=time.time(), ok=False, output=str(error))


def load_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def store(path, data):
    temporary = path.with_suffix(".tmp")
    with os.fdopen(os.open(temporary, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600), "wb") as file:
        file.write(data)
        if path.parent == ROOT:
            file.flush()
            os.fsync(file.fileno())
    temporary.replace(path)
    if path.parent == ROOT and os.name == "posix":
        fd = os.open(ROOT, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def store_json(path, value):
    store(path, json.dumps(value).encode("utf-8"))


from functools import lru_cache
from zoneinfo import ZoneInfo


@lru_cache(maxsize=8192)
def local_hour(prefix):
    try:
        utc = datetime.strptime(prefix, "%Y%m%dT%H").replace(tzinfo=timezone.utc)
        return utc.astimezone(ZoneInfo("Europe/Amsterdam")).strftime("%Y-%m-%d %H")
    except ValueError:
        return ""


def time_filter(query):
    day = query.get("dag", [""])[0]
    hour = query.get("uur", [""])[0]
    if not day and not hour:
        return "1", ()
    if day:
        datetime.strptime(day, "%Y-%m-%d")
    if hour and not re.fullmatch("[01][0-9]|2[0-3]", hour):
        raise ValueError
    return "local_hour(substr(name,1,11)) LIKE ?", ((day or "%") + " " + (hour or "%"),)


PHOTO_SOURCE = "(SELECT p.*, m.direction FROM photo p LEFT JOIN measurement m ON m.name=p.name)"
MEASURE_SOURCE = "(SELECT m.*, p.color, p.vehicle FROM measurement m LEFT JOIN photo p ON p.name=m.name)"


def archive_filter(query):
    period, args = time_filter(query)
    clauses, values = [period], list(args)
    for key, op in (("min", ">="), ("max", "<=")):
        value = query.get(key, [""])[0]
        if value:
            if not re.fullmatch("[0-9]{1,5}", value):
                raise ValueError
            clauses.append("speed " + op + " ?")
            values.append(int(value))
    if query.get("snel") == ["1"]:
        clauses.append("speed > 35")
    for key, column, choices in (("kleur", "color", COLORS), ("type", "vehicle", VEHICLES),
                                 ("richting", "direction", ("A-B", "B-A", "Onbekend"))):
        value = query.get(key, [""])[0]
        if value:
            if value not in choices:
                raise ValueError
            if key == "richting" and value == "Onbekend":
                clauses.append("direction IS NULL")
            else:
                clauses.append(column + " = ?")
                values.append(value)
    return " AND ".join(clauses), values


def open_archive():
    database = sqlite3.connect(ROOT / "foto-index.sqlite", check_same_thread=False)
    # The HTTP server and the capture worker use the same connection.  WAL and
    # a short busy timeout prevent a harmless overlap from turning into a lost
    # measurement or an intermittent "database is locked" response.
    database.execute("PRAGMA busy_timeout = 5000")
    database.execute("PRAGMA journal_mode = WAL")
    database.execute("PRAGMA synchronous = NORMAL")
    database.create_function("local_hour", 1, local_hour, deterministic=True)
    database.row_factory = sqlite3.Row
    with database:
        database.execute("""
            CREATE TABLE IF NOT EXISTS photo (
                name TEXT PRIMARY KEY, size INTEGER NOT NULL, speed INTEGER,
                color TEXT NOT NULL DEFAULT 'Onbekend', vehicle TEXT NOT NULL DEFAULT 'Onbekend'
            )
        """)
        database.execute("CREATE INDEX IF NOT EXISTS fast_photo ON photo(name) WHERE speed > 35")
        database.execute("""CREATE TABLE IF NOT EXISTS recognition (
            name TEXT PRIMARY KEY, features TEXT NOT NULL, color TEXT, vehicle TEXT
        )""")
        # Avoid scanning every unlabelled passage to find a few confirmed examples.
        database.execute("""CREATE INDEX IF NOT EXISTS recognition_labelled
            ON recognition((color IS NOT NULL OR vehicle IS NOT NULL))
            WHERE color IS NOT NULL OR vehicle IS NOT NULL""")
        database.execute("DELETE FROM recognition WHERE color IS NULL AND vehicle IS NULL AND name NOT IN (SELECT name FROM photo)")
        database.execute("CREATE INDEX IF NOT EXISTS slow_photo ON photo(name) WHERE speed < 25")
        database.execute("CREATE TEMP TABLE found (name TEXT PRIMARY KEY, size INTEGER)")
        database.executemany("INSERT INTO found VALUES (?, ?)", (
            (entry.name, entry.stat(follow_symlinks=False).st_size)
            for entry in os.scandir(photos)
            if PHOTO_NAME.fullmatch(entry.name) and entry.is_file(follow_symlinks=False)
        ))
        database.execute("DELETE FROM photo WHERE name NOT IN (SELECT name FROM found)")
        database.execute("""
            INSERT INTO photo(name, size, color, vehicle)
            SELECT name, size, 'Onbekend', 'Onbekend' FROM found WHERE true
            ON CONFLICT(name) DO UPDATE SET size = excluded.size
        """)
        database.execute("DROP TABLE found")
        database.execute("""CREATE TABLE IF NOT EXISTS measurement (
            name TEXT PRIMARY KEY, speed INTEGER NOT NULL, channel INTEGER, direction TEXT
        )""")
        columns = {column[1] for column in database.execute("PRAGMA table_info(measurement)")}
        if "dark" not in columns:
            database.execute("ALTER TABLE measurement ADD COLUMN dark INTEGER")
        if "photo_status" not in columns:
            database.execute("ALTER TABLE measurement ADD COLUMN photo_status TEXT")
        database.execute("""UPDATE measurement SET photo_status = CASE
            WHEN EXISTS(SELECT 1 FROM photo WHERE photo.name = measurement.name) THEN 'saved'
            ELSE 'interrupted' END WHERE photo_status = 'pending'""")
        database.execute("CREATE TABLE IF NOT EXISTS migration (name TEXT PRIMARY KEY)")
        if database.execute("INSERT OR IGNORE INTO migration VALUES ('measurements-v1')").rowcount:
            database.execute("""INSERT INTO measurement(name, speed)
                SELECT name, speed FROM photo WHERE speed IS NOT NULL""")
        # Verbatim A-B/B-A labels from the original 24 December passage images.
        if database.execute("INSERT OR IGNORE INTO migration VALUES ('direction-20261224')").rowcount:
            database.executemany("UPDATE measurement SET direction=? WHERE name=? AND direction IS NULL", (
                ("A-B", "20261224T150208892115Z-2da1cea9.jpg"),
                ("A-B", "20261224T150240443717Z-f8002aad.jpg"),
                ("B-A", "20261224T150302695634Z-4d53c21e.jpg"),
                ("B-A", "20261224T150305813798Z-5278c9b0.jpg"),
                ("B-A", "20261224T150319441243Z-b1291174.jpg"),
                ("A-B", "20261224T150505268425Z-92851084.jpg"),
                ("B-A", "20261224T150536161921Z-95e93ec8.jpg"),
                ("B-A", "20261224T150604770833Z-d89d4d3d.jpg"),
                ("A-B", "20261224T150731486175Z-fbf22015.jpg"),
                ("B-A", "20261224T150756212202Z-03fc2721.jpg"),
                ("B-A", "20261224T150817008761Z-7ce62ac7.jpg"),
                ("A-B", "20261224T150839315795Z-42f2706e.jpg"),
                ("B-A", "20261224T151018864733Z-7d1a70eb.jpg"),
                ("B-A", "20261224T151049253003Z-40f15277.jpg"),
                ("B-A", "20261224T151107443810Z-4161ac8c.jpg"),
                ("A-B", "20261224T151159023465Z-aaad5242.jpg"),
                ("B-A", "20261224T151255461292Z-22dfdc96.jpg"),
                ("A-B", "20261224T151318464926Z-38d0d6a6.jpg"),
                ("B-A", "20261224T151617149993Z-a2f2bba1.jpg"),
                ("A-B", "20261224T151713879134Z-db1219ae.jpg"),
                ("A-B", "20261224T151731980714Z-899111da.jpg"),
                ("B-A", "20261224T151818445226Z-673b5c10.jpg"),
                ("A-B", "20261224T151836430362Z-3efaa3c7.jpg"),
                ("B-A", "20261224T151910901773Z-ecafc33f.jpg"),
                ("A-B", "20261224T151926423060Z-2df0cb20.jpg"),
                ("B-A", "20261224T151942189302Z-0f4e833c.jpg"),
                ("A-B", "20261224T152027892454Z-bf51b3df.jpg"),
                ("B-A", "20261224T152037256120Z-3205c3af.jpg"),
                ("B-A", "20261224T152041598622Z-fa14c259.jpg"),
                ("A-B", "20261224T152044697229Z-3c26f2db.jpg"),
                ("A-B", "20261224T152048056568Z-27a1ad95.jpg"),
                ("B-A", "20261224T152328876291Z-f2d08aa4.jpg"),
                ("B-A", "20261224T152341687164Z-ccad1168.jpg"),
                ("B-A", "20261224T152448432378Z-ee7e8e28.jpg"),
                ("A-B", "20261224T152616724475Z-dcaa2696.jpg"),
                ("B-A", "20261224T152755854185Z-35c85b4f.jpg"),
                ("A-B", "20261224T152850383071Z-36544fae.jpg"),
                ("A-B", "20261224T152903369138Z-1ebb8f71.jpg"),
                ("B-A", "20261224T153121432281Z-eac6a3f7.jpg"),
                ("B-A", "20261224T153225895266Z-2c393d94.jpg"),
                ("B-A", "20261224T153343007113Z-676d32cc.jpg"),
                ("B-A", "20261224T153346049394Z-15a87c5d.jpg"),
                ("A-B", "20261224T153438868854Z-843884b2.jpg"),
                ("A-B", "20261224T153800351287Z-4d81a029.jpg"),
                ("A-B", "20261224T153938283254Z-8adc82b2.jpg"),
                ("B-A", "20261224T154040474538Z-886ecd48.jpg"),
                ("A-B", "20261224T154219562917Z-2365d4b0.jpg"),
                ("B-A", "20261224T154300241041Z-865f1ea4.jpg"),
                ("B-A", "20261224T154327589135Z-aa1f3094.jpg"),
                ("B-A", "20261224T154351223290Z-439c1a8a.jpg"),
                ("B-A", "20261224T154404739489Z-e34c0019.jpg"),
                ("A-B", "20261224T154535359501Z-cd474659.jpg"),
            ))
        # Reolink playback, local time 16:12 (cyclists) and 16:18 (pedestrians).
        if database.execute("INSERT OR IGNORE INTO migration VALUES ('direction-video-20261224')").rowcount:
            database.executemany("UPDATE measurement SET direction=? WHERE name=? AND direction IS NULL", (
                ("A-B", "20261224T151220284048Z-efabe22e.jpg"),
                ("B-A", "20261224T151821971895Z-dc1cfa4b.jpg"),
            ))
    return database


def remove_photo(name):
    with archive:
        (photos / name).unlink(missing_ok=True)
        archive.execute("DELETE FROM photo WHERE name = ?", (name,))
        archive.execute("DELETE FROM recognition WHERE name = ?", (name,))


def clean_archive():
    with PHOTO_LOCK:
        used = archive.execute("SELECT coalesce(sum(size), 0) FROM photo").fetchone()[0]
        while used > PHOTO_LIMIT:
            batch = archive.execute(
                "SELECT name, size FROM photo WHERE speed < 25 ORDER BY name LIMIT 100"
            ).fetchall()
            if not batch:
                break
            for name, size in batch:
                remove_photo(name)
                used -= size
                if used <= PHOTO_LIMIT:
                    return


def archive_maintenance():
    while True:
        try:
            clean_archive()
        except (OSError, sqlite3.Error) as error:
            print(f"Fotoarchief opschonen mislukt: {error}", file=sys.stderr)
        time.sleep(60)


def calibration(value):
    points, meters = value["points"], float(value["meters"])
    if not math.isfinite(meters) or not 0.1 <= meters <= 200 or len(points) != 2:
        raise ValueError()
    clean = []
    for x, y in points:
        if not (20 <= x <= 780 and 55 <= y <= 575):
            raise ValueError()
        clean.append([round(x), round(y)])
    if clean[0] == clean[1]:
        raise ValueError()
    return {"points": clean, "meters": meters}


@dataclass
class VehicleTrack:
    box: tuple
    stamp: float
    velocity: float = 0
    sightings: int = 1
    first_crossing: tuple | None = None
    completed: bool = False
    best: tuple | None = None
    gray: object = None
    last_seen: float | None = None
    pending: tuple | None = None
    motion_steps: int = 0


def box_center(box):
    return (box[0] + box[2]) / 2


def overlap(a, b):
    intersection = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    area = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1])
    return intersection / (area - intersection) if intersection else 0


class LineMotion:
    """Pair separate motion onsets at the two calibrated lines when no vehicle is tracked."""
    def __init__(self, points):
        self.points = points
        self.previous = None
        self.active = [False, False]
        self.first = None
        self.until = -math.inf

    def update(self, stamp, gray, frame, enabled, dark):
        if not enabled:
            self.previous = self.first = None
            self.active = [False, False]
            return []
        strips = [gray.crop((x-6, y-22, x+6, y+22))
                  for x, y in self.points]
        previous, self.previous = self.previous, strips
        if previous is None or stamp < self.until:
            return []
        from PIL import ImageChops
        active = [sum(ImageChops.difference(a, b).histogram()[26:]) > .2 * a.width * a.height
                  for a, b in zip(strips, previous)]
        starts = [i for i in range(2) if active[i] and not self.active[i]]
        self.active = active
        if len(starts) == 2:
            self.first = None
        if len(starts) != 1:
            return []
        line = starts[0]
        if self.first is None or stamp - self.first[1] > 9:
            self.first = line, stamp
            return []
        elapsed = stamp - self.first[1]
        if line == self.first[0]:
            return []
        self.first = None
        if elapsed < .25:
            return []
        self.until = stamp + 1
        return [(elapsed, "A-B" if line else "B-A", (0, frame, None, None, dark))]


class LightMode:
    """Require sustained changes so headlights and shadows don't switch modes."""
    def __init__(self):
        self.dark = None
        self.since = None

    def update(self, stamp, brightness, sky=None):
        # The upper centre of this camera sees the sky, even when the road
        # and brick houses are dark. Ignore isolated lamps and headlights.
        if sky is not None:
            brightness = max(brightness, sky * .8)
        if self.dark is None:
            self.dark = brightness < 115
        switch = brightness > 125 if self.dark else brightness < 105
        if not switch:
            self.since = None
        elif self.since is None or stamp < self.since:
            self.since = stamp
        elif stamp - self.since >= 4:
            self.dark = not self.dark
            self.since = None
        return self.dark


class VehicleTracker:
    def __init__(self, points, flow=None):
        self.lines = [point[0] for point in points]
        self.tracks = []
        self.last = None
        self.flow = flow
        self.history = deque(maxlen=12)

    def update(self, stamp, detections, frame, dark, person, gray=None):
        if self.last is not None and stamp <= self.last:
            self.tracks.clear()
            self.history.clear()
        self.last = stamp
        self.tracks = [track for track in self.tracks if stamp - track.stamp <= .75 and
                       (track.last_seen is None or stamp - track.last_seen <= .85)]
        available = set(range(len(detections)))
        pairs = []
        for index, track in enumerate(self.tracks):
            elapsed = stamp - track.stamp
            x = box_center(track.box)
            predicted = x + track.velocity * elapsed
            for candidate, (_, _, box) in enumerate(detections):
                dx = box_center(box) - x
                dy = abs(box[3] - track.box[3])
                drift = abs(box_center(box) - predicted)
                # Perspective accelerates the apparent motion near the center of this wide-angle view.
                # The first match has no velocity estimate yet.
                tolerance = 850 if track.sightings == 1 and not track.motion_steps else 440
                if dy <= 80 and abs(dx) <= 38 + 1000 * elapsed and drift <= 45 + tolerance * elapsed:
                    if abs(track.velocity) > 65 and dx * track.velocity < 0 and abs(dx) > 25:
                        continue
                    pairs.append((drift + dy * 1.4 - 20 * overlap(track.box, box), index, candidate))
        matched = set()
        passages = []
        assignments = []
        for _, index, candidate in sorted(pairs):
            if index in matched or candidate not in available:
                continue
            matched.add(index)
            available.remove(candidate)
            assignments.append((index, detections[candidate], True))
        if self.flow is not None and gray is not None:
            for index, track in enumerate(self.tracks):
                if index in matched or track.gray is None:
                    continue
                box = self.flow(track.gray, gray, track.box)
                if box is not None:
                    assignments.append((index, (0, 7, box), False))
        for index, (score, kind, box), observed in assignments:
            track = self.tracks[index]
            start, end = box_center(track.box), box_center(box)
            elapsed = stamp - track.stamp
            crossed = [(line, (position - start) / (end - start))
                       for line, position in enumerate(self.lines)
                       if start < position <= end or end <= position < start]
            direction = 1 if end > start else -1
            track.velocity = .4 * track.velocity + .6 * (end - start) / elapsed
            if observed:
                track.sightings += 1
                track.last_seen = stamp
            elif abs(end - start) >= 3:
                track.motion_steps += 1
            if observed and not person and min(self.lines) - 25 <= end <= max(self.lines) + 25:
                quality = score - abs(end - sum(self.lines) / 2) / 800
                if track.best is None or quality > track.best[0]:
                    track.best = quality, frame, kind, box, dark
            for line, fraction in sorted(crossed, key=lambda crossing: crossing[1]):
                when = track.stamp + elapsed * fraction
                first = track.first_crossing
                if first is None or first[0] == line or first[2] != direction:
                    track.first_crossing = line, when, direction
                elif not track.completed and track.pending is None and .25 <= when - first[1] <= 9:
                    track.pending = (when - first[1], "A-B" if line == 1 else "B-A",
                                     track.best if not person else None)
                else:
                    track.first_crossing = line, when, direction
            confirmed = track.sightings >= 3 or (track.sightings >= 2 and track.motion_steps >= 2)
            if track.pending and confirmed:
                passages.append(track.pending)
                track.pending = None
                track.completed = True
            track.stamp, track.box, track.gray = stamp, box, gray
        for candidate in sorted(available):
            score, kind, box = detections[candidate]
            track = VehicleTrack(box, stamp, gray=gray, last_seen=stamp)
            if not person:
                track.best = score - abs(box_center(box) - sum(self.lines) / 2) / 800, frame, kind, box, dark
            if self.flow is not None and gray is not None:
                later_box, later_gray, later_stamp = box, gray, stamp
                for past_stamp, past_gray in reversed(self.history):
                    if stamp - past_stamp > .65:
                        break
                    past_box = self.flow(later_gray, past_gray, later_box)
                    if past_box is None:
                        break
                    start, end = box_center(past_box), box_center(later_box)
                    for line, position in enumerate(self.lines):
                        if start < position <= end or end <= position < start:
                            when = past_stamp + (later_stamp - past_stamp) * (position - start) / (end - start)
                            track.first_crossing = line, when, 1 if end > start else -1
                    later_box, later_gray, later_stamp = past_box, past_gray, past_stamp
            self.tracks.append(track)
        if gray is not None:
            self.history.append((stamp, gray))
        return passages


class VehicleRecognition:
    def __init__(self):
        import cv2
        import numpy

        self.cv, self.np = cv2, numpy
        cv2.setNumThreads(max(1, min(4, int(os.environ.get("VIDEO_CV_THREADS", "2" if os.environ.get("VIDEO_FOLDER") else "4")))))
        directory = Path(os.environ.get("MODEL_DIR", str(ROOT / "model")))
        directory.mkdir(exist_ok=True)
        names = ("deploy.prototxt", "mobilenet_iter_73000.caffemodel")
        for name in names:
            path = directory / name
            if not path.exists():
                if OFFLINE:
                    raise FileNotFoundError(f"Offline model ontbreekt: {path}")
                url = "https://raw.githubusercontent.com/chuanqi305/MobileNet-SSD/master/" + name
                with urlopen(url, timeout=30) as response:
                    data = response.read(25_000_001)
                if not 0 < len(data) <= 25_000_000:
                    raise ValueError("Ongeldig modelbestand")
                store(path, data)
        self.net = cv2.dnn.readNetFromCaffe(*(str(directory / name) for name in names))
        self.lock = threading.Lock()
        self.night_net = None
        try:
            night_path = directory / "yolox_tiny.onnx"
            if not night_path.exists():
                if OFFLINE:
                    raise FileNotFoundError(f"Offline nachtmodel ontbreekt: {night_path}")
                url = ("https://github.com/Megvii-BaseDetection/YOLOX/releases/download/"
                       "0.1.1rc0/yolox_tiny.onnx")
                with urlopen(url, timeout=30) as response:
                    data = response.read(30_000_001)
                if not 0 < len(data) <= 30_000_000:
                    raise ValueError("Ongeldig nachtmodelbestand")
                store(night_path, data)
            self.night_net = cv2.dnn.readNetFromONNX(str(night_path))
        except Exception as error:
            print(f"Nachtmodel niet beschikbaar ({type(error).__name__}); standaardmodel wordt gebruikt.", flush=True)
        grids, strides = [], []
        for stride in (8, 16, 32):
            y, x = numpy.mgrid[:416 // stride, :416 // stride]
            grids.append(numpy.stack((x, y), axis=-1).reshape(-1, 2))
            strides.extend([stride] * x.size)
        self.night_grid = numpy.concatenate(grids)
        self.night_strides = numpy.array(strides)[:, None]

    def objects(self, bgr):
        cv, np = self.cv, self.np
        blob = cv.dnn.blobFromImage(bgr, 1 / 127.5, (300, 300), (127.5,) * 3)
        with self.lock:
            self.net.setInput(blob)
            return self.net.forward().reshape(-1, 7).copy()

    def candidates(self, detections, points, size, offset=(0, 0), minimum_score=.65):
        width, height = size
        ox, oy = offset
        candidates = []
        for _, kind, score, left, top, right, bottom in detections:
            if int(kind) not in (6, 7, 14, 107) or score < minimum_score:
                continue
            box = (ox + max(0, round(left * width)), oy + max(0, round(top * height)),
                   ox + min(width, round(right * width)), oy + min(height, round(bottom * height)))
            l, t, r, b = box
            if r - l >= 24 and b - t >= 18 and any(
                l - 12 <= x <= r + 12 and t - 22 <= y <= b + 22 for x, y in points
            ):
                candidates.append((float(score), int(kind), box))
        return candidates

    @staticmethod
    def sees_person(detections):
        return any(int(row[1]) == 15 and row[2] >= .25 for row in detections)

    def detect(self, image, point, *, other_point=None):
        bgr = self.cv.cvtColor(self.np.asarray(image), self.cv.COLOR_RGB2BGR)
        detections = self.objects(bgr)
        if self.sees_person(detections):
            return None
        points = (point,) if other_point is None else (point, other_point)
        candidates = self.candidates(detections, points, image.size)
        if not candidates or (other_point is not None and len(candidates) != 1):
            return None
        _, kind, box = max(candidates)
        return kind, image.crop(box)

    def brighten(self, bgr):
        cv, np = self.cv, self.np
        lab = cv.cvtColor(bgr, cv.COLOR_BGR2LAB)
        contrast = cv.createCLAHE(clipLimit=2.2, tileGridSize=(8, 8)).apply(lab[:, :, 0])
        lab[:, :, 0] = np.uint8(255 * np.power(contrast / 255, .72))
        return cv.cvtColor(lab, cv.COLOR_LAB2BGR)

    def motion(self, before, after, box):
        cv, np = self.cv, self.np
        height, width = before.shape
        l, t, r, b = box
        l, t, r, b = max(0, l + 5), max(0, t + 5), min(width, r - 5), min(height, b - 5)
        if r - l < 12 or b - t < 12:
            return None
        corners = cv.goodFeaturesToTrack(before[t:b, l:r], 36, .025, 5)
        if corners is None or len(corners) < 6:
            return None
        corners += np.float32((l, t))
        moved, valid, _ = cv.calcOpticalFlowPyrLK(before, after, corners, None, winSize=(23, 23), maxLevel=3)
        if moved is None:
            return None
        back, reverse, _ = cv.calcOpticalFlowPyrLK(after, before, moved, None, winSize=(23, 23), maxLevel=3)
        if back is None:
            return None
        good = valid.ravel().astype(bool) & reverse.ravel().astype(bool)
        good &= np.linalg.norm((back - corners).reshape(-1, 2), axis=1) < 2.5
        offsets = (moved - corners).reshape(-1, 2)[good]
        if len(offsets) < 6:
            return None
        center = np.median(offsets, axis=0)
        inliers = offsets[np.linalg.norm(offsets - center, axis=1) <= 6]
        if len(inliers) < 6 or len(inliers) < len(offsets) * .65:
            return None
        dx, dy = map(round, np.median(inliers, axis=0))
        if abs(dx) > 160 or abs(dy) > 55:
            return None
        return box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy

    def night_objects(self, bgr):
        cv, np = self.cv, self.np
        height, width = bgr.shape[:2]
        scale = 416 / max(height, width)
        w, h = round(width * scale), round(height * scale)
        padded = np.full((416, 416, 3), 114, dtype=np.uint8)
        padded[:h, :w] = cv.resize(bgr, (w, h))
        blob = cv.dnn.blobFromImage(padded)
        with self.lock:
            self.night_net.setInput(blob)
            outputs = self.night_net.forward()[0].copy()
        scores = outputs[:, 4:5] * outputs[:, 5:]
        classes = scores.argmax(axis=1)
        confidence = scores.max(axis=1)
        mask = np.isin(classes, (0, 2, 3, 5, 7)) & (confidence >= .25)
        boxes = outputs[mask, :4].copy()
        boxes[:, :2] = (boxes[:, :2] + self.night_grid[mask]) * self.night_strides[mask] / scale
        boxes[:, 2:] = np.exp(boxes[:, 2:]) * self.night_strides[mask] / scale
        result = []
        # Keep YOLOX trucks separate from buses in the shared SSD-style IDs.
        kinds = {0: 15, 2: 7, 3: 14, 5: 6, 7: 107}
        for (x, y, w, h), score, kind in zip(boxes, confidence[mask], classes[mask]):
            result.append((0, kinds[kind], float(score), (x - w / 2) / width, (y - h / 2) / height,
                           (x + w / 2) / width, (y + h / 2) / height))
        return result

    def traffic(self, image, points, light, stamp):
        cv, np = self.cv, self.np
        bgr = cv.cvtColor(np.asarray(image), cv.COLOR_RGB2BGR)
        width, height = image.size
        top = max(0, min(y for _, y in points) - 135)
        bottom = min(height, max(y for _, y in points) + 150)
        street = bgr[top:bottom:4, ::4]
        sky = bgr[height//7:height//3:4, width//4:3*width//4:4]
        dark = light.update(stamp, np.median(cv.cvtColor(street, cv.COLOR_BGR2GRAY)),
                            np.median(cv.cvtColor(sky, cv.COLOR_BGR2GRAY)))
        if dark and self.night_net is not None:
            detections = self.night_objects(bgr[top:bottom])
            confidence = .29
        else:
            crop = bgr[top:bottom]
            detections = self.objects(self.brighten(crop) if dark else crop)
            confidence = .38 if dark else .46
        scans = [(detections, width, bottom - top, 0, top)]
        person = any(self.sees_person(rows) for rows, *_ in scans)
        candidates = []
        for rows, w, h, ox, oy in scans:
            for _, kind, score, left, upper, right, lower in rows:
                if int(kind) not in (6, 7, 14, 107) or score < confidence:
                    continue
                box = (ox + max(0, round(left * w)), oy + max(0, round(upper * h)),
                       ox + min(w, round(right * w)), oy + min(h, round(lower * h)))
                l, t, r, b = box
                if r - l >= 24 and b - t >= 18 and min(y for _, y in points) - 30 <= b <= bottom:
                    candidates.append((float(score), int(kind), box))
        unique = []
        for candidate in sorted(candidates, reverse=True):
            if all(overlap(candidate[2], known[2]) < .35 for known in unique):
                unique.append(candidate)
        return unique, dark, person

    def photo_contains_person(self, image, dark):
        cv = self.cv
        bgr = cv.cvtColor(self.np.asarray(image), cv.COLOR_RGB2BGR)
        if self.sees_person(self.objects(bgr)):
            return True
        if not dark:
            return False
        if self.night_net is not None and any(
            self.sees_person(self.night_objects(bgr[:, left:right]))
            for left, right in ((0, 480), (320, 800))
        ):
            return True
        adjusted = self.brighten(bgr)
        return self.sees_person(self.objects(adjusted)) or any(
            self.sees_person(self.objects(adjusted[:, left:right]))
            for left, right in ((0, 480), (320, 800))
        )


def pixel_color(h, s, v):
    if v < 64:
        return "Zwart"
    if s < 42:
        if v > 205:
            return "Wit"
        return "Grijs" if v < 155 else "Zilver"
    if h < 10 or h >= 232:
        return "Rood"
    if h < 28:
        return "Bruin" if v < 146 else "Oranje"
    if h < 48:
        return "Beige" if s < 100 else "Geel"
    if h < 115:
        return "Groen"
    if h < 185:
        return "Blauw"
    return "Overig"


def vehicle_features(crop):
    width, height = crop.size
    paint = crop.crop((width // 5, height * 2 // 5, width * 4 // 5, height * 4 // 5))
    pixels = list(paint.resize((20, 12)).convert("HSV").getdata())
    counts = [0] * len(COLORS)
    for pixel in pixels:
        counts[COLORS.index(pixel_color(*pixel))] += 1
    color = [count / len(pixels) for count in counts]
    light = sum(pixel[2] for pixel in pixels) / len(pixels)
    shape = [value / 255 for value in crop.convert("L").resize((12, 8)).getdata()]
    mean = sum(shape) / len(shape)
    return color, [min(width / height, 5) / 5] + [value - mean for value in shape], light


@lru_cache(maxsize=1024)
def recognition_features(encoded):
    # Read-only callers; content keys also pick up corrections from other containers.
    return json.loads(encoded)


def learned_label(vector, samples, feature, column, limit):
    neighbors = []
    for sample in samples:
        if sample[column] is None:
            continue
        previous = recognition_features(sample["features"])[feature]
        distance = math.sqrt(sum((a - b) ** 2 for a, b in zip(vector, previous)) / len(vector))
        if feature == 1:
            distance += abs(vector[0] - previous[0]) / 2
        if distance <= limit:
            neighbors.append((distance, sample[column]))
    closest = sorted(neighbors)[:3]
    if len(closest) >= 2 and len({label for _, label in closest}) == 1:
        return closest[0][1]
    return None


def classify_vehicle(kind, palette, shape, light, samples, *, dark=False):
    dominant = max(range(len(COLORS)), key=palette.__getitem__)
    color = "Onbekend"
    # Infrared and enhanced night footage cannot establish paint colour.
    if not dark and light >= 50:
        color = learned_label(palette, samples, 0, "color", .12) or (
            COLORS[dominant] if palette[dominant] >= .55 else "Onbekend")
    # The generic car detector also fires on vans and agricultural vehicles.
    # Only confirmed local examples may refine that broad detection.
    vehicle = "Motorfiets" if kind == 14 else (
        learned_label(shape, samples, 1, "vehicle", .13) or
        {6: "Bus", 107: "Vrachtwagen"}.get(kind, "Onbekend"))
    return color, vehicle


def backfill_archive_photo(channel):
    """Index one old photo between videos, without rewriting images or measurements."""
    if recognition is None:
        return False
    try:
        config = load_json(ROOT / "metingen.json", {}).get(str(channel))
        if not config or not config.get("points"):
            return False
        with PHOTO_LOCK, archive:
            archive.execute("""CREATE TABLE IF NOT EXISTS similarity_archive (
                name TEXT PRIMARY KEY, status TEXT NOT NULL)""")
            row = archive.execute("""SELECT p.name FROM photo p
                LEFT JOIN measurement m ON m.name=p.name
                LEFT JOIN recognition r ON r.name=p.name
                LEFT JOIN similarity_archive a ON a.name=p.name
                WHERE r.name IS NULL AND a.name IS NULL AND coalesce(m.channel, ?)=?
                ORDER BY p.name LIMIT 1""", (channel, channel)).fetchone()
        if row is None:
            return False
        name = row["name"]
        if not PHOTO_NAME.fullmatch(name):
            status, features = "invalid", None
        else:
            status, features = "no-unambiguous-vehicle", None
            try:
                with Image.open(photos / name) as source:
                    image = source.convert("RGB").resize((800, 600), Image.Resampling.LANCZOS)
                detected = recognition.detect(image, config["points"][0], other_point=config["points"][1])
                if detected is not None:
                    palette, shape, _ = vehicle_features(detected[1])
                    features = json.dumps([palette, shape])
                    status = "indexed"
            except OSError:
                status = "unreadable"
        with PHOTO_LOCK, archive:
            if features is not None:
                archive.execute("""INSERT OR IGNORE INTO recognition(name, features)
                    SELECT name, ? FROM photo WHERE name=?""", (features, name))
            archive.execute("INSERT OR IGNORE INTO similarity_archive VALUES (?, ?)", (name, status))
        print(f"Archieffoto voor vergelijkbare auto's: {name} ({status})", flush=True)
        return True
    except Exception as error:
        # A failed archive lookup must never abort or relabel a video import.
        print(f"Archieffoto-index tijdelijk niet beschikbaar: {error}", file=sys.stderr, flush=True)
        return False


def train_archive(points):
    with PHOTO_LOCK:
        if archive.execute("SELECT 1 FROM migration WHERE name = 'archive-training-v1'").fetchone():
            return
        rows = archive.execute("""SELECT p.name, p.color, p.vehicle, r.features
            FROM photo p LEFT JOIN recognition r ON r.name = p.name
            WHERE (p.color != 'Onbekend' OR p.vehicle != 'Onbekend')
              AND r.color IS NULL AND r.vehicle IS NULL""").fetchall()
    trained = 0
    for row in rows:
        features = row["features"]
        if features is None:
            try:
                with Image.open(photos / row["name"]) as source:
                    image = source.convert("RGB").resize((800, 600), Image.Resampling.LANCZOS)
                detected = recognition.detect(image, points[0], other_point=points[1])
                if detected is None:
                    continue
                palette, shape, _ = vehicle_features(detected[1])
                features = json.dumps([palette, shape])
            except OSError:
                continue
        with PHOTO_LOCK, archive:
            trained += archive.execute("""INSERT INTO recognition(name, features, color, vehicle)
                SELECT p.name, ?, nullif(p.color, 'Onbekend'), nullif(p.vehicle, 'Onbekend')
                FROM photo p WHERE p.name = ? AND p.color = ? AND p.vehicle = ?
                ON CONFLICT(name) DO UPDATE SET color = excluded.color, vehicle = excluded.vehicle
                WHERE recognition.color IS NULL AND recognition.vehicle IS NULL""",
                (features, row["name"], row["color"], row["vehicle"])).rowcount
    with PHOTO_LOCK, archive:
        archive.execute("INSERT OR IGNORE INTO migration VALUES ('archive-training-v1')")
    print(f"Herkenning aangevuld met {trained} archieffoto's.", flush=True)


def save_photo(selection, config, passage, channel, now, name, speed):
    elapsed, direction = passage
    _, frame, kind, box, dark = selection
    image = frame.reformat(width=800, height=600, format="rgb24").to_image()
    if recognition.photo_contains_person(image, dark):
        return "person"
    status = "saved_dark" if dark else "saved"
    color = vehicle = "Onbekend"
    if box is not None:
        palette, shape, light = vehicle_features(image.crop(box))
    if PHOTO_LABELS_ENABLED and box is not None:
        with PHOTO_LOCK:
            # The expression equality lets SQLite read the partial index in rowid
            # order, preserving exactly the same latest 1000 confirmed examples.
            samples = archive.execute("""SELECT features, color, vehicle FROM recognition
                WHERE (color IS NOT NULL OR vehicle IS NOT NULL)
                  AND (color IS NOT NULL OR vehicle IS NOT NULL)=1
                ORDER BY rowid DESC LIMIT 1000""").fetchall()
        color, vehicle = classify_vehicle(kind, palette, shape, light, samples, dark=dark)
    image = frame.to_image()
    image = ImageOps.autocontrast(image, cutoff=1, preserve_tone=True)
    image = image.filter(ImageFilter.UnsharpMask(radius=1.3, percent=70, threshold=4))
    sx, sy = image.width / 800, image.height / 600
    speed_font = ImageFont.load_default(size=max(1, round(34 * sy)))
    label_font = ImageFont.load_default(size=max(1, round(18 * sy)))
    draw = ImageDraw.Draw(image)
    for label, (x, y) in zip("AB", config["points"]):
        draw.line((x * sx, (y - 22) * sy, x * sx, (y + 22) * sy), fill="#63ffcf", width=max(1, round(4 * sx)))
        draw.text(((x - 6) * sx, (y - 45) * sy), label, fill="#ffffff", font=label_font, stroke_width=2, stroke_fill="#0b141a")
    draw.rectangle((0, 0, image.width, 82 * sy), fill="#0b141a")
    draw.text((18 * sx, 5 * sy), f"{speed} km/u  |  {direction}", fill="#63ffcf", font=speed_font)
    local_now = now.astimezone(ZoneInfo("Europe/Amsterdam"))
    draw.text((18 * sx, 50 * sy), f"{local_now:%d-%m-%Y %H:%M:%S}  |  Kanaal {channel}  |  {elapsed:.2f} s",
              fill="white", font=label_font)
    output = io.BytesIO()
    image.save(output, "JPEG", quality=95, subsampling=0)
    with PHOTO_LOCK, archive:
        store(photos / name, output.getbuffer())
        archive.execute("INSERT INTO photo(name, size, speed, color, vehicle) VALUES (?, ?, ?, ?, ?)",
                        (name, output.tell(), speed, color, vehicle))
        if box is not None:
            archive.execute("INSERT INTO recognition(name, features) VALUES (?, ?)",
                            (name, json.dumps([palette, shape])))
    return status


def process_captures():
    while True:
        try:
            selection, config, passage, channel, now, name, speed = CAPTURES.get()
            try:
                status = save_photo(selection, config, passage, channel, now, name, speed)
            except Exception as error:
                print(f"Passagefoto overgeslagen: {error}", file=sys.stderr)
                status = "error"
            with PHOTO_LOCK, archive:
                archive.execute("UPDATE measurement SET photo_status = ? WHERE name = ?", (status, name))
        except Exception as error:
            # Keep the worker alive even when the archive is temporarily
            # unavailable.  The next capture is still allowed to proceed.
            print(f"Foto-worker tijdelijk niet beschikbaar: {error}", file=sys.stderr)
            time.sleep(1)


def connect(user, password):
    global latest, message
    failures = 0
    while True:
        with LOCK:
            channel, version = channel_now, revision
            config = settings.get(str(channel))
            latest = None
            message = f"Verbinden met kanaal {channel}..."
        tracker = VehicleTracker(config["points"], recognition.motion) if config and recognition else None
        motion = LineMotion(config["points"]) if config else None
        light = LightMode()
        last_tracking = -math.inf
        last_frame = -math.inf
        last_detection = -math.inf
        last_person = -math.inf
        dark = person = False
        stage = "Hub zoeken"
        try:
            address = hub_address(HUB)
            stage = "RTSP openen"
            url = f'rtsp://{quote(user, safe="")}:{quote(password, safe="")}@{address}:554/Preview_{channel:02d}_main'
            with av.open(url, options={"rtsp_transport": "tcp", "allowed_media_types": "video"},
                         timeout=(8, 6)) as source:
                stage = "Videobeeld ontvangen"
                last_preview = -math.inf
                last_change = time.monotonic()
                for frame in source.decode(video=0):
                    with LOCK:
                        if version != revision:
                            break
                    stamp = frame.time if frame.time is not None else time.monotonic()
                    if stamp <= last_frame or stamp - last_frame > 1:
                        if motion:
                            motion = LineMotion(config["points"])
                        if tracker:
                            tracker = VehicleTracker(config["points"], recognition.motion)
                        last_tracking = last_detection = -math.inf
                        last_person = -math.inf
                        light = LightMode()
                        dark = person = False
                    last_frame = stamp
                    if time.monotonic() - last_change > 15:
                        raise TimeoutError("Geen nieuwe beelden")
                    preview_due = stamp < last_preview or stamp - last_preview >= .125
                    tracking_due = motion is not None and stamp - last_tracking >= .04
                    if not preview_due and not tracking_due:
                        continue
                    image = frame.reformat(width=800, height=600, format="rgb24").to_image()
                    if preview_due:
                        output = io.BytesIO()
                        image.save(output, "JPEG", quality=84)
                        with LOCK:
                            if version != revision:
                                break
                            latest = time.monotonic(), output.getvalue(), stamp
                            message = (
                                ("Alleen bewegingsmeting zonder foto's." if config else "Stel de meetlijnen in.")
                                if recognition is None else
                                ("Licht meten…" if light.dark is None else
                                 ("Nachtstand" if dark else "Daglicht") + " · Voertuigen volgen tussen de meetlijnen.") if config else
                                "Sla de meetlijnen en afstand op om te meten."
                            )
                        if last_preview == -math.inf:
                            print(f"Livebeeld ontvangen op kanaal {channel}.", flush=True)
                        failures = 0
                        last_change = time.monotonic()
                        last_preview = stamp
                    if not tracking_due:
                        continue
                    last_tracking = stamp
                    detections = []
                    if tracker and not 0 <= stamp - last_detection < (.21 if dark else .16):
                        last_detection = stamp
                        detections, dark, person = recognition.traffic(image, config["points"], light, stamp)
                        if person and stamp - last_person > 4:
                            print("Persoon in beeld; geen passagefoto van dit beeld.", flush=True)
                        if person:
                            last_person = stamp
                    gray = image.convert("L")
                    passages = tracker.update(stamp, detections, frame, dark, person,
                                              recognition.np.asarray(gray)) if tracker else []
                    idle = not tracker or (not person and not tracker.tracks and not passages)
                    passages.extend(motion.update(stamp, gray, frame, idle, dark))
                    for elapsed, direction, selection in passages:
                        with SETTINGS_LOCK:
                            if version != revision:
                                break
                            now = datetime.now(timezone.utc)
                            name = now.strftime("%Y%m%dT%H%M%S%fZ") + "-" + secrets.token_hex(4) + ".jpg"
                            speed = round(config["meters"] * 3.6 / elapsed)
                            status = "person" if selection is None else "pending"
                            if not tracker:
                                status, selection = "unavailable", None
                            with PHOTO_LOCK, archive:
                                archive.execute("""INSERT INTO measurement(name, speed, channel, direction, photo_status, dark)
                                    VALUES (?, ?, ?, ?, ?, ?)""",
                                    (name, speed, channel, direction, status, int(dark) if tracker else None))
                            if selection is not None:
                                try:
                                    CAPTURES.put_nowait((selection, config, (elapsed, direction), channel, now, name, speed))
                                except queue.Full:
                                    with PHOTO_LOCK, archive:
                                        archive.execute("UPDATE measurement SET photo_status = 'busy' WHERE name = ?",
                                                        (name,))
                if version != revision:
                    continue
                raise EOFError("Stream afgesloten")
        except Exception as error:
            if version != revision:
                continue
            denied = stage == "RTSP openen" and (
                getattr(error, "errno", None) in (401, 403)
                or re.search(r"\b(401|403)\b|unauthorized|forbidden", str(error), re.I)
            )
            failures = min(failures + 1, 5)
            delay = 300 if denied else min(30, 2 ** failures)
            if denied:
                reason = "Toegang geweigerd door de Hub. Controleer de inloggegevens."
            elif stage == "Hub zoeken":
                reason = ("Hub gevonden, RTSP-poort 554 niet bereikbaar."
                          if isinstance(error, ConnectionError) else "Home Hub nog niet gevonden.")
            else:
                reason = f"{stage} mislukt op kanaal {channel}."
            with LOCK:
                if revision != version:
                    continue
                latest = None
                message = f"{reason} Nieuwe poging over {delay} s."
            # Never include exception text: PyAV may include the login URL.
            print(f"{message} ({type(error).__name__})", flush=True)
            until = time.monotonic() + delay
            while version == revision and time.monotonic() < until:
                time.sleep(.25)



class Page(BaseHTTPRequestHandler):
    def trusted_peer(self):
        peer = self.client_address[0]
        return (ip_address(peer) in GALLERY_NETWORK or
                load_json(ROOT / "browser-station.json", None) == peer)

    def local_host(self):
        if self.trusted_peer():
            return self.headers.get("Host", "").lower()
        return ""

    def remote_view(self):
        return bool(PUBLIC_HOST and self.headers.get("Host", "").lower() == PUBLIC_HOST)

    def log_message(self, *args):
        pass

    def authorized(self):
        if self.remote_view():
            return False
        key = self.headers.get("X-Key", "")
        supplied = hashlib.sha256(key.encode()).hexdigest()
        if secrets.compare_digest(supplied, os.environ["ACCESS_HASH"]):
            return True
        with AUTH_LOCK:
            return sessions.get(key, 0) > time.monotonic()

    def settings_login(self, body):
        peer = self.client_address[0]
        if not self.trusted_peer():
            return self.send_error(403)
        username, password = body["user"], body["password"]
        if not all(isinstance(value, str) and value for value in (username, password)):
            raise ValueError()
        now = time.monotonic()
        with AUTH_LOCK:
            for address in list(login_attempts):
                if login_attempts[address][0] <= now:
                    del login_attempts[address]
            until, attempts = login_attempts.get(peer, (now + 60, 0))
            if attempts >= 5:
                return self.send_error(429)
            login_attempts[peer] = until, attempts + 1
        if username != "admin" or password != "admin":
            return self.send_error(403)
        with AUTH_LOCK:
            for token in list(sessions):
                if sessions[token] <= now:
                    del sessions[token]
            token = secrets.token_urlsafe(32)
            sessions[token] = now + SESSION_SECONDS
        self.reply(json.dumps({"session": token}).encode(), "application/json")

    def reply(self, body, mime, status=200, headers=None):
        self.send_response(status)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        for name, value in (headers or {}).items():
            self.send_header(name, str(value))
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass

    def do_GET(self):
        if self.path.startswith("/koppel/"):
            peer = ip_address(self.client_address[0])
            digest = hashlib.sha256(self.path[8:].encode()).hexdigest()
            if (self.headers.get("Host", "").lower() not in SITE_HOSTS
                    or not any(peer in ip_network(net) for net in
                               ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
                    or not secrets.compare_digest(digest, os.getenv("PAIR_HASH", ""))):
                return self.send_error(403)
            with AUTH_LOCK:
                target = ROOT / "browser-station.json"
                if target.exists():
                    return self.send_error(403)
                store_json(target, str(peer))
            return self.reply(b"", "text/plain", 303, {"Location": "/", "Referrer-Policy": "no-referrer"})
        if not self.remote_view() and self.local_host() not in SITE_HOSTS:
            return self.send_error(403)
        if self.path == "/":
            return self.reply(PAGE, "text/html; charset=utf-8")
        url = urlsplit(self.path)
        if url.path == "/video-calibration":
            if not self.authorized():
                return self.send_error(403)
            with SETTINGS_LOCK:
                profiles = load_json(ROOT / "video-calibration.json", {})
            return self.reply(json.dumps(profiles).encode(), "application/json")
        if self.path == "/video-status":
            if not self.authorized():
                return self.send_error(403)
            return self.reply(json.dumps(video_import.status()).encode(), "application/json")
        if self.path == "/status":
            with LOCK:
                result = {
                    "message": message, "channel": channel_now, "saved": saved,
                    "connected": bool(latest and time.monotonic() - latest[0] < 3),
                    "running": bool(worker and worker.is_alive()),
                    "calibration": settings.get(str(channel_now)),
                    "remembered": (ROOT / "hub-login.json").exists(),
                }
            return self.reply(json.dumps(result).encode(), "application/json")
        if self.path == "/beeld":
            with LOCK:
                picture, channel, saved_channel = latest, channel_now, saved
            if picture and time.monotonic() - picture[0] < 3:
                return self.reply(picture[1], "image/jpeg", headers={
                    "X-Time": picture[2], "X-Channel": channel, "X-Saved": saved_channel,
                })
            return self.send_error(404)
        if url.path == "/sessie":
            return self.reply(json.dumps({"admin": self.authorized()}).encode(), "application/json")
        if url.path == "/github-update-status":
            if not self.authorized():
                return self.send_error(403)
            with GITHUB_UPDATE_LOCK:
                return self.reply(json.dumps(github_update).encode(), "application/json")
        if self.path == "/fotos":
            with PHOTO_LOCK:
                names = [row[0] for row in archive.execute("SELECT name FROM photo ORDER BY name DESC LIMIT 30")]
            return self.reply(json.dumps(names).encode(), "application/json")
        if url.path == "/ranglijst":
            with PHOTO_LOCK:
                entries = [dict(row) for row in archive.execute("""SELECT m.name, m.speed, m.channel,
                    m.direction, m.dark, m.photo_status, p.name IS NOT NULL AS photo, p.color, p.vehicle
                    FROM measurement m LEFT JOIN photo p ON p.name = m.name
                    WHERE m.speed > 35 ORDER BY m.speed DESC, m.name DESC LIMIT 25""")]
            return self.reply(json.dumps({"measurements": entries, "more": False}).encode(),
                              "application/json")
        if url.path == "/metingen":
            query = parse_qs(url.query)
            before = query.get("voor", ["~"])[0]
            if before != "~" and not PHOTO_NAME.fullmatch(before):
                return self.send_error(400)
            clauses = ["m.name < ?"]
            params = [before]
            search = query.get("zoek", [""])[0].strip()
            if search:
                clauses.append("lower(m.name || ' ' || coalesce(m.channel,'') || ' ' || coalesce(m.direction,'') || ' ' || coalesce(p.color,'') || ' ' || coalesce(p.vehicle,'')) LIKE ?")
                params.append('%' + search.lower() + '%')
            for key, op in (("min", ">="), ("max", "<=")):
                value = query.get(key, [""])[0]
                if value:
                    try: float(value)
                    except ValueError: return self.send_error(400)
                    clauses.append(f"m.speed {op} ?")
                    params.append(float(value))
            if query.get("foto", [""])[0] in ("0", "1"):
                clauses.append("(p.name IS NOT NULL) = ?")
                params.append(int(query["foto"][0]))
            with PHOTO_LOCK:
                entries = [dict(row) for row in archive.execute("""SELECT m.name, m.speed, m.channel,
                    m.direction, m.dark, m.photo_status, p.name IS NOT NULL AS photo, p.color, p.vehicle
                    FROM measurement m LEFT JOIN photo p ON p.name = m.name
                    WHERE """ + " AND ".join(clauses) + " ORDER BY m.name DESC LIMIT ?",
                    (*params, PHOTO_PAGE_SIZE + 1))]
            return self.reply(json.dumps({"measurements": entries[:PHOTO_PAGE_SIZE],
                                          "more": len(entries) > PHOTO_PAGE_SIZE}).encode(),
                              "application/json")
        if url.path in ("/foto-overzicht", "/foto-statistieken"):
            try:
                period, params = archive_filter(parse_qs(url.query))
            except ValueError:
                return self.send_error(400)
        if url.path == "/foto-overzicht":
            query = parse_qs(url.query)
            before = query.get("voor", [None])[0]
            if before is not None and not PHOTO_NAME.fullmatch(before):
                return self.send_error(400)
            sql = ("SELECT name, speed, color, vehicle, direction FROM " + PHOTO_SOURCE +
                   " WHERE name < ? AND " + period + " ORDER BY name DESC LIMIT ?")
            with PHOTO_LOCK:
                entries = [dict(row) for row in archive.execute(sql, (before or "~", *params, PHOTO_PAGE_SIZE + 1))]
            return self.reply(json.dumps({"photos": entries[:PHOTO_PAGE_SIZE],
                                          "more": len(entries) > PHOTO_PAGE_SIZE}).encode(), "application/json")
        if url.path == "/foto-statistieken":
            with PHOTO_LOCK:
                counts = [dict(row) for row in archive.execute(
                    """SELECT color, vehicle, count(*) AS count, count(speed) AS measured,
                              avg(speed) AS average, min(speed) AS minimum, max(speed) AS maximum,
                              count(CASE WHEN speed < 25 THEN 1 END) AS under25,
                              count(CASE WHEN speed BETWEEN 25 AND 35 THEN 1 END) AS from25to35,
                              count(CASE WHEN speed > 35 THEN 1 END) AS above35
                       FROM """ + PHOTO_SOURCE + " WHERE " + period + " GROUP BY vehicle, color", params
                )]
                overall = dict(archive.execute("""SELECT count(speed) AS measured, avg(speed) AS average, min(speed) AS minimum, max(speed) AS maximum,
                    count(CASE WHEN speed < 25 THEN 1 END) AS under25,
                    count(CASE WHEN speed BETWEEN 25 AND 35 THEN 1 END) AS from25to35,
                    count(CASE WHEN speed > 35 THEN 1 END) AS above35
                    FROM """ + MEASURE_SOURCE + " WHERE " + period, params).fetchone())
                directions = [dict(row) for row in archive.execute(
                    "SELECT direction, count(*) AS count, count(speed) AS measured, avg(speed) AS average FROM "
                    + MEASURE_SOURCE + " WHERE " + period + " GROUP BY direction", params)]
                hours = [dict(row) for row in archive.execute(
                    "SELECT substr(name,1,8) || 'T' || substr(name,10,2) AS bucket, count(*) AS count FROM " +
                    MEASURE_SOURCE + " WHERE " + period +
                    " GROUP BY bucket ORDER BY bucket DESC LIMIT 48", params)]
                for row in hours:
                    bucket = row.pop("bucket")
                    row["hour"] = f"{bucket[:4]}-{bucket[4:6]}-{bucket[6:8]}T{bucket[9:11]}:00:00Z"
                hours.reverse()
                used, eligible = archive.execute(
                    "SELECT coalesce(sum(size), 0), count(CASE WHEN speed < 25 THEN 1 END) FROM photo"
                ).fetchone()
            result = {"counts": counts, "overall": overall, "hours": hours, "directions": directions, "bytes": used, "eligible": eligible, "limit": PHOTO_LIMIT,
                      "colors": COLORS, "vehicles": VEHICLES}
            return self.reply(json.dumps(result).encode(), "application/json")
        name = self.path.removeprefix("/fotos/")
        if self.path.startswith("/fotos/") and PHOTO_NAME.fullmatch(name):
            try:
                return self.reply((photos / name).read_bytes(), "image/jpeg")
            except FileNotFoundError:
                pass
        self.send_error(404)

    def json_body(self):
        size = int(self.headers.get("Content-Length", 0))
        if not 1 <= size <= 4096:
            raise ValueError()
        return json.loads(self.rfile.read(size))

    def do_POST(self):
        global channel_now, saved, revision, latest, message, worker
        host = self.local_host()
        origin = self.headers.get("Origin", "").lower()
        if self.remote_view():
            allowed = False
        else:
            allowed = host in SITE_HOSTS and origin == "http://" + host
        if not allowed:
            return self.send_error(403)
        if self.path != "/instellingen/login" and not self.authorized():
            return self.send_error(403)
        try:
            if self.path == "/github-update":
                with GITHUB_UPDATE_LOCK:
                    if github_update["running"]:
                        return self.reply(json.dumps(github_update).encode(), "application/json", 202)
                    github_update.update(running=True, started=time.time(), finished=None,
                                         ok=None, output="GitHub-update gestart.")
                threading.Thread(target=run_github_update, daemon=True).start()
                return self.reply(json.dumps(github_update).encode(), "application/json", 202)
            if self.path == "/video-import":
                return video_import.upload(self)
            if self.path == "/video-stop":
                video_import.cancel.set()
                return self.reply(b"{}", "application/json")
            body = self.json_body()
            if self.path == "/video-calibration":
                config = calibration(body)
                channel = body["channel"]
                if type(channel) is not int or not 1 <= channel <= 64 or abs(config['points'][0][0] - config['points'][1][0]) < 20:
                    raise ValueError()
                with SETTINGS_LOCK:
                    path = ROOT / "video-calibration.json"
                    profiles = load_json(path, {})
                    profiles[str(channel)] = config
                    store_json(path, profiles)
                return self.reply(b"{}", "application/json")
            if self.path == "/instellingen/login":
                return self.settings_login(body)
            if self.path == "/github-update":
                with GITHUB_UPDATE_LOCK:
                    if github_update["running"]:
                        return self.send_error(409)
                    github_update.update(running=True, started=time.time(), finished=None, ok=None, output="GitHub-update gestart...")
                threading.Thread(target=run_github_update, daemon=True).start()
                return self.reply(json.dumps({"started": True}).encode(), "application/json")
            if self.path == "/uitloggen":
                with AUTH_LOCK:
                    sessions.pop(self.headers.get("X-Key", ""), None)
                return self.reply(b"{}", "application/json")
            if self.path == "/meting-verwijderen":
                name = body["name"]
                if not PHOTO_NAME.fullmatch(name):
                    raise ValueError()
                with PHOTO_LOCK, archive:
                    deleted = archive.execute("DELETE FROM measurement WHERE name = ?", (name,)).rowcount
                if not deleted:
                    return self.send_error(404)
                return self.reply(b"", "text/plain", 204)
            if self.path == "/foto-bewerken":
                name, color, vehicle = body["name"], body["color"], body["vehicle"]
                speed = body.get("speed")
                if not PHOTO_NAME.fullmatch(name) or color not in COLORS or vehicle not in VEHICLES or (
                    speed is not None and (type(speed) is not int or not 0 <= speed <= 6000)
                ):
                    raise ValueError()
                with PHOTO_LOCK, archive:
                    updated = archive.execute(
                        "UPDATE photo SET speed = coalesce(speed, ?), color = ?, vehicle = ? WHERE name = ?",
                        (speed, color, vehicle, name),
                    ).rowcount
                    if updated and body.get("learn") is True:
                        archive.execute("UPDATE recognition SET color = ?, vehicle = ? WHERE name = ?",
                                        (None if color == "Onbekend" else color,
                                         None if vehicle == "Onbekend" else vehicle, name))
                if not updated:
                    return self.send_error(404)
                return self.reply(b"", "text/plain", 204)
            if self.path == "/foto-verwijderen":
                name = body["name"]
                if not PHOTO_NAME.fullmatch(name):
                    raise ValueError()
                with PHOTO_LOCK:
                    remove_photo(name)
                return self.reply(b"", "text/plain", 204)
            with SETTINGS_LOCK, LOCK:
                if self.path == "/login":
                    if worker and worker.is_alive():
                        return self.send_error(409)
                    user, password = body["user"], body["password"]
                    remember = body["remember"]
                    if not all(isinstance(value, str) and value for value in (user, password)) or type(remember) is not bool:
                        raise ValueError()
                    if remember:
                        store_json(ROOT / "hub-login.json", [user, password])
                    else:
                        (ROOT / "hub-login.json").unlink(missing_ok=True)
                    message = "Verbinden..."
                    worker = threading.Thread(target=connect, args=(user, password), daemon=True)
                    worker.start()
                elif self.path == "/kanaal":
                    channel = body["channel"]
                    if type(channel) is not int or not 1 <= channel <= 64:
                        raise ValueError()
                    channel_now = channel
                    revision += 1
                    latest = None
                    message = "Kanaal wisselen..." if worker and worker.is_alive() else "Log in bij de Hub."
                elif self.path == "/bewaar":
                    if body["channel"] != channel_now or not latest or time.monotonic() - latest[0] >= 3:
                        return self.send_error(409)
                    store_json(ROOT / "metingen.json", {**settings, "start": channel_now})
                    saved = channel_now
                elif self.path == "/meting":
                    if body["channel"] != channel_now:
                        return self.send_error(409)
                    config = calibration(body)
                    updated = {**settings, str(channel_now): config, "start": channel_now}
                    store_json(ROOT / "metingen.json", updated)
                    settings[str(channel_now)] = config
                    saved = channel_now
                    revision += 1
                else:
                    return self.send_error(404)
        except (ValueError, KeyError, TypeError):
            return self.send_error(400)
        except (OSError, sqlite3.Error):
            return self.send_error(500)
        self.reply(b"", "text/plain", 204)


def site_version(root):
    revision_file = root / "REVISION"
    if revision_file.is_file():
        revision = revision_file.read_text(encoding="ascii").strip()
        if re.fullmatch(r"[0-9a-f]{40}", revision):
            return revision[:12]
    import subprocess
    try:
        def git(*args):
            return subprocess.check_output(
                ["git", "-C", str(root), *args], stderr=subprocess.DEVNULL,
                timeout=5, text=True).strip()

        files = ["nas.py", "nas.html", "hub_address.py", "offline_video.py"]
        commit = git("rev-parse", "--short", "HEAD")
        changed = git("status", "--porcelain", "--", *files)
        return commit + (" (lokale wijzigingen)" if changed else "")
    except (OSError, subprocess.SubprocessError):
        return "onbekend"


def watch_video_folder():
    configured_folder = os.environ.get("VIDEO_FOLDER", "").strip()
    if not configured_folder:
        return
    folder = Path(configured_folder).expanduser()
    channel = int(os.environ.get("VIDEO_CHANNEL", "1"))
    extensions = {".mp4", ".mkv", ".avi", ".mov", ".ts", ".m4v"}
    stable = {}
    completed = set()
    # This one-time rebuild is for the QNAP deployment with its read-only
    # /video-source mount, not arbitrary local video-import installations.
    rebuild = os.environ.get("VIDEO_REBUILD_ONCE", "1" if folder == Path("/video-source") else "0") == "1"
    with PHOTO_LOCK:
        reset_done = not rebuild or bool(archive.execute("SELECT 1 FROM migration WHERE name=?",
                                                         (REBUILD_MIGRATION,)).fetchone())
    while True:
        try:
            if not folder.is_dir():
                video_import.update(folder=str(folder), folder_error="Videomap niet bereikbaar")
                time.sleep(15)
                continue
            video_import.update(folder=str(folder), folder_error=None)
            # Do not materialize/sort the entire tree. Only one video is
            # decoded at a time; the next scan handles new FTP arrivals.
            for path in folder.rglob("*"):
                if path.suffix.lower() not in extensions or not path.is_file():
                    continue
                try:
                    stat = path.stat()
                    key = str(path)
                    previous = stable.get(key)
                    current = (stat.st_size, stat.st_mtime_ns)
                    if previous != current:
                        stable[key] = current
                        completed.discard(key)
                        continue
                    if key in completed or stat.st_size <= 0:
                        continue
                    try:
                        start = filename_time(path)
                    except ValueError as error:
                        # No guesses: never measure with a modification time.
                        print(f"Video overgeslagen ({path.name}): {error}", flush=True)
                        video_import.update(folder_error=f"{path.name}: {error}")
                        completed.add(key)
                        continue
                    preview = ROOT / "clean-site" / "sample.jpg"
                    if not reset_done or not preview.exists():
                        # Before the irreversible one-time reset, verify that
                        # the active calibration, model and a real video work.
                        video_import.folder_config(channel)
                        with path.open("rb") as video_file, av.open(video_file) as sample:
                            frame = next(sample.decode(video=0))
                            if not preview.exists():
                                preview.parent.mkdir(parents=True, exist_ok=True)
                                frame.reformat(width=800, height=600, format="rgb24").to_image().save(preview)
                            del frame
                    if not reset_done:
                        if clear_old_measurements_once(sys.modules[__name__]):
                            print("Alle oude meetfoto's en metingen verwijderd. Herverwerking gestart met bestandsnaamtijd en bestaande kalibratie.", flush=True)
                        reset_done = True
                    print(f"Video verwerken: {path.name}", flush=True)
                    if video_import.import_path(path, channel=channel, start=start):
                        completed.add(key)
                        print(f"Video gereed: {path.name}", flush=True)
                        backfill_archive_photo(channel)
                except Exception as error:
                    print(f"Video uit map niet verwerkt ({path.name}): {error}", file=sys.stderr, flush=True)
                    video_import.update(folder_error=f"{path.name}: {error}")
            backfill_archive_photo(channel)
            time.sleep(max(5, int(os.environ.get("VIDEO_SCAN_SECONDS", "15"))))
        except Exception as error:
            print(f"Videoscanner tijdelijk niet beschikbaar: {error}", file=sys.stderr)
            video_import.update(folder_error=str(error))
            time.sleep(15)


def main():
    global PAGE, av, Image, ImageDraw, ImageFont, ImageFilter, ImageOps, photos, settings, archive, recognition
    global saved, channel_now, revision, latest, message, worker
    global video_import
    if PAGE is None:
        PAGE = Path(__file__).with_name("nas.html").read_bytes()
    if b"GitHub-versie onbekend" in PAGE and "__file__" in globals():
        label = site_version(Path(__file__).resolve().parent)
        PAGE = PAGE.replace(b"GitHub-versie onbekend", ("GitHub-versie " + label).encode())
    ROOT.mkdir(exist_ok=True, parents=True)
    lib = Path(os.environ.get("LIB_DIR", str(ROOT / "lib")))
    sys.path.insert(0, str(lib))
    if not OFFLINE and not (lib / "ready").exists():
        subprocess.run([sys.executable, "-m", "pip", "install", "--only-binary=:all:", "--no-cache-dir",
                        "--upgrade", "--target", str(lib), "av==16.0.1", "Pillow>=11.3,<13"], check=True)
        (lib / "ready").touch()
    import av
    from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps
    av.logging.set_level(av.logging.PANIC)
    recognition = None
    try:
        if not OFFLINE and not (lib / "vehicle-filter-ready").exists():
            subprocess.run([sys.executable, "-m", "pip", "install", "--only-binary=:all:", "--no-cache-dir",
                            "--target", str(lib), "opencv-python-headless==4.12.0.88"], check=True)
            (lib / "vehicle-filter-ready").touch()
        recognition = VehicleRecognition()
    except Exception as error:
        print(f"Voertuigfilter niet beschikbaar: {error}", file=sys.stderr)
    photos = ROOT / "fotos"
    photos.mkdir(exist_ok=True)
    archive = open_archive()
    video_import = VideoImport(sys.modules[__name__])
    if os.environ.get("VIDEO_FOLDER"):
        threading.Thread(target=watch_video_folder, daemon=True).start()
    threading.Thread(target=process_captures, daemon=True).start()
    threading.Thread(target=archive_maintenance, daemon=True).start()
    settings = load_json(ROOT / "metingen.json", {})
    pref = ROOT / "kanaal.txt"
    saved = settings.pop("start", None)
    if saved is None:
        saved = int(pref.read_text()) if pref.exists() else 0
        if not saved and len(settings) == 1:
            saved = int(next(iter(settings)))
    channel_now = saved or 1
    if os.environ.get("VIDEO_WORKER_ONLY") == "1":
        print("Videoscanner gestart; site draait in afzonderlijke container.", flush=True)
        threading.Event().wait()
        return
    if recognition is not None and PHOTO_LABELS_ENABLED:
        training_points = settings.get(str(channel_now), {}).get("points", DEFAULT_POINTS)
        threading.Thread(target=train_archive, args=(training_points,), daemon=True).start()
    revision = 0
    latest = worker = None
    message = "Offline gereed. Open Lokale video verwerken." if OFFLINE else "Log in bij de Hub."
    credentials = load_json(ROOT / "hub-login.json", None)
    if credentials and not OFFLINE:
        worker = threading.Thread(target=connect, args=credentials, daemon=True)
        worker.start()
    ThreadingHTTPServer((os.environ.get("BIND_ADDRESS", "0.0.0.0"), 8765), Page).serve_forever()


if __name__ == "__main__":
    main()

