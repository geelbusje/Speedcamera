"""QNAP site with an atomic GitHub update."""
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from http.cookies import SimpleCookie, CookieError
from collections import deque
import getpass
import hashlib
import secrets
import tempfile
import time
from pathlib import Path
from urllib.request import Request, urlopen
import json
import os
import sqlite3
import stat
import shutil
import re
import sys
import threading
from datetime import date, datetime, timedelta, timezone
from contextlib import closing
from functools import lru_cache
import math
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
VEHICLES = ("Onbekend", "Personenauto", "Bestelauto", "Vrachtwagen", "Bus", "Motorfiets", "Tractor", "Fiets", "Overig")
COLORS = ("Onbekend", "Wit", "Zwart", "Grijs", "Zilver", "Rood", "Blauw", "Groen", "Geel", "Oranje", "Bruin", "Beige", "Overig")


VIDEO_EXTENSIONS = {".mp4", ".mkv", ".avi", ".mov", ".ts", ".m4v"}
VIDEO_TIME = re.compile(r"(?<!\d)(\d{8})[T_ -]?(\d{6})(Z)?(?!\d)", re.I)
VIDEO_QUEUE_INTERVAL = 60
VIDEO_QUEUE_LOCK = threading.Lock()
video_queue = {"pending": None, "updated": None}


def count_pending_videos(folder, database, channel=1, pending_days=None):
    """Count eligible not-yet-completed recordings without opening video contents.

    The scanner records video_file only after a successful import. Check the
    same resolved path, channel, size and mtime against the completed source.
    Do not count invalid filenames or empty files the scanner would ignore.
    """
    folder = folder.resolve(strict=True)

    def scan_error(error):
        raise error

    pending = 0
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
        # Validate the schema even when the folder is empty.
        db.execute("SELECT f.path FROM video_file f JOIN video_source s ON s.source=f.source LIMIT 0")
        for directory, _, filenames in os.walk(folder, onerror=scan_error):
            for filename in filenames:
                path = Path(directory) / filename
                if path.suffix.lower() not in VIDEO_EXTENSIONS:
                    continue
                try:
                    info = path.lstat()
                    if stat.S_ISLNK(info.st_mode):
                        path_key = path.resolve(strict=True)
                        info = path_key.stat()
                    else:
                        path_key = path
                    if not stat.S_ISREG(info.st_mode) or info.st_size <= 0:
                        continue
                    key = str(path_key)
                except FileNotFoundError:
                    # An FTP arrival may disappear while scanning.
                    continue
                known = db.execute("""SELECT 1 FROM video_file f JOIN video_source s ON s.source=f.source
                    WHERE f.path=? AND f.channel=? AND f.size=? AND f.mtime_ns=?""",
                    (key, channel, info.st_size, info.st_mtime_ns)).fetchone()
                if known:
                    continue
                match = VIDEO_TIME.search(path.stem)
                if not match:
                    continue
                try:
                    datetime.strptime(match[1] + match[2], "%Y%m%d%H%M%S")
                except ValueError:
                    continue
                pending += 1
                if pending_days is not None:
                    stamp = datetime.strptime(match[1] + match[2], "%Y%m%d%H%M%S")
                    zone = timezone.utc if match[3] else ZoneInfo("Europe/Amsterdam")
                    day = stamp.replace(tzinfo=zone).astimezone(ZoneInfo("Europe/Amsterdam")).date()
                    # A recording starting before midnight may cross into the next day.
                    pending_days.update((day.isoformat(), (day + timedelta(days=1)).isoformat()))
    return pending


def refresh_video_queue():
    pending_days = set()
    try:
        pending = count_pending_videos(
            Path(os.environ.get("VIDEO_FOLDER", "/video-source")),
            Path(os.environ.get("MEASUREMENT_DB", "/data/foto-index.sqlite")),
            int(os.environ.get("VIDEO_CHANNEL", "1")), pending_days)
    except (OSError, sqlite3.Error, ValueError, RuntimeError):
        pending = None
    with VIDEO_QUEUE_LOCK:
        video_queue.update(pending=pending, pendingDays=sorted(pending_days) if pending is not None else None, updated=time.time())


def video_queue_loop():
    while True:
        refresh_video_queue()
        time.sleep(VIDEO_QUEUE_INTERVAL)


def video_queue_status():
    with VIDEO_QUEUE_LOCK:
        result = dict(video_queue)
    if result["updated"] is not None and time.time() - result["updated"] > 3 * VIDEO_QUEUE_INTERVAL:
        result["pending"] = None
    return result


GALLERY_PAGE_SIZE = 20
DIRECTIONS = ("Afferden uit", "Afferden in", "Onbekend")
WEEKDAYS = ("maandag", "dinsdag", "woensdag", "donderdag", "vrijdag", "zaterdag", "zondag")
DIRECTION_RANK = "CASE m.direction WHEN 'A-B' THEN 0 WHEN 'B-A' THEN 1 ELSE 2 END"
DIRECTION_LABEL = "CASE m.direction WHEN 'A-B' THEN 'Afferden uit' WHEN 'B-A' THEN 'Afferden in' ELSE 'Onbekend' END"
GALLERY_ORDERS = {
    "newest": "p.name DESC",
    "oldest": "p.name ASC",
    "speed-desc": "coalesce(m.speed, p.speed) IS NULL, coalesce(m.speed, p.speed) DESC, p.name DESC",
    "speed-asc": "coalesce(m.speed, p.speed) IS NULL, coalesce(m.speed, p.speed) ASC, p.name DESC",
    "direction-out": DIRECTION_RANK + ", p.name DESC",
    "direction-in": "CASE m.direction WHEN 'B-A' THEN 0 WHEN 'A-B' THEN 1 ELSE 2 END, p.name DESC",
}


def direction_label(value):
    return {"A-B": DIRECTIONS[0], "B-A": DIRECTIONS[1]}.get(value, DIRECTIONS[2])


def date_filters(query, name):
    """Match Dutch calendar dates against the UTC timestamp in the filename."""
    clauses, values = [], []
    local = ZoneInfo("Europe/Amsterdam")
    dates = {}
    for key in ("from", "to"):
        raw = query.get(key, [""])[0].strip()
        if raw:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
                raise ValueError("Gebruik een geldige datum.")
            dates[key] = datetime.strptime(raw, "%Y-%m-%d").replace(tzinfo=local)
    if dates.get("from") and dates.get("to") and dates["from"] > dates["to"]:
        raise ValueError("De einddatum ligt voor de begindatum.")
    for key, op in (("from", ">="), ("to", "<")):
        if key in dates:
            boundary = dates[key] + (timedelta(days=1) if key == "to" else timedelta())
            clauses.append(f"{name} {op} ?")
            values.append(boundary.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%S"))
    return clauses, values


@lru_cache(maxsize=4096)
def measurement_weekday(hour):
    try:
        stamp = datetime.strptime(hour, "%Y%m%dT%H").replace(tzinfo=timezone.utc)
        return WEEKDAYS[stamp.astimezone(ZoneInfo("Europe/Amsterdam")).weekday()]
    except (ValueError, TypeError):
        return None


def gallery_filters(query):
    """Build a parameterized filter for read-only gallery queries."""
    clauses, values = date_filters(query, "p.name")
    def value(key):
        return query.get(key, [""])[0].strip()

    speeds = {}
    for key, op in (("min", ">="), ("max", "<=")):
        raw = value(key)
        if raw:
            speed = float(raw)
            if not math.isfinite(speed) or not 0 <= speed <= 99999:
                raise ValueError("Kies een geldige snelheid.")
            speeds[key] = speed
            clauses.append(f"coalesce(m.speed, p.speed) {op} ?")
            values.append(speed)
    if speeds.get("min", 0) > speeds.get("max", 99999):
        raise ValueError("De maximumsnelheid ligt onder de minimumsnelheid.")

    raw = value("direction")
    if raw:
        label = {"A-B": DIRECTIONS[0], "B-A": DIRECTIONS[1]}.get(raw, raw)
        if label not in DIRECTIONS:
            raise ValueError("Kies een geldige rijrichting.")
        clauses.append(f"({DIRECTION_LABEL}) = ?")
        values.append(label)

    weekday = value("weekday").lower()
    if weekday:
        if weekday not in WEEKDAYS:
            raise ValueError("Kies een geldige weekdag.")
        clauses.append("measurement_weekday(substr(p.name,1,11)) = ?")
        values.append(weekday)

    search = value("q")
    if len(search) > 100:
        raise ValueError("De zoektekst mag maximaal 100 tekens bevatten.")
    # Search metadata, not image contents. Each word must match somewhere.
    # instr uses literal text: % and _ aren't wildcards.
    fields = ("p.name || ' ' || coalesce(m.speed, p.speed, '') || ' km/u ' || "
              "coalesce(m.direction, 'Onbekend') || ' ' || (" + DIRECTION_LABEL +
              ")")
    for term in search.lower().split():
        if term in WEEKDAYS:
            clauses.append("measurement_weekday(substr(p.name,1,11)) = ?")
            values.append(term)
            continue
        if re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?", term):
            clauses.append("substr(measurement_time(p.name), 12, ?) = ?")
            values.extend((len(term), term))
            continue
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", term):
            term = datetime.strptime(term, "%Y-%m-%d").strftime("%d-%m-%Y")
        text = fields
        if any(c.isdigit() for c in term) and any(c in term for c in '-:/'):
            text += " || ' ' || measurement_time(p.name)"
        clauses.append(f"instr(lower({text}), ?) > 0")
        values.append(term)
    return (" WHERE " + " AND ".join(clauses) if clauses else ""), values


def youtube_links(names):
    """Read confirmed video IDs from the separate uploader queue."""
    if not names:
        return {}
    path = DATA / "youtube" / "queue.sqlite"
    if not path.is_file():
        return {}
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            rows = db.execute("SELECT name, video FROM job WHERE name IN (" +
                              ",".join("?" for _ in names) + ")", names).fetchall()
        return {name: "https://youtu.be/" + video for name, video in rows
                if isinstance(video, str) and re.fullmatch(r"[A-Za-z0-9_-]{11}", video)}
    except (OSError, sqlite3.Error):
        return {}


def visual_distance(encoded, reference):
    """Appearance ranking only; this does not establish vehicle identity."""
    try:
        a, b = json.loads(encoded), json.loads(reference)
        if [len(v) for v in a] != [len(v) for v in b] or len(a) != 2:
            return 999.0
        distances = [sum((float(x)-float(y))**2 for x, y in zip(v, w))/len(v)
                     for v, w in zip(a, b)]
        result = sum(distances)
        return result if math.isfinite(result) else 999.0
    except (TypeError, ValueError, ZeroDivisionError, OverflowError, KeyError, IndexError):
        return 999.0


def gallery_page(db, query, page):
    where, params = gallery_filters(query)
    order = GALLERY_ORDERS.get(query.get("sort", ["newest"])[0])
    if order is None:
        raise ValueError("Kies een geldige sortering.")
    db.create_function("measurement_time", 1, measurement_time, deterministic=True)
    db.create_function("measurement_weekday", 1, measurement_weekday, deterministic=True)
    source = " FROM photo p LEFT JOIN measurement m ON m.name=p.name"
    similar = query.get("similar", [""])[0]
    if similar:
        if len(similar) > 100 or not re.fullmatch(r"[A-Za-z0-9_.-]+", similar):
            raise ValueError("Kies een geldige referentiefoto.")
        exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='recognition'").fetchone()
        reference = db.execute("SELECT features FROM recognition WHERE name=?", (similar,)).fetchone() if exists else None
        if not reference:
            raise ValueError("Deze foto is nog niet geïndexeerd of bevat geen eenduidig herkenbaar voertuig. Bestaande foto’s worden na de scannerupdate geleidelijk verwerkt.")
        db.create_function("visual_distance", 1, lambda features: visual_distance(features, reference[0]), deterministic=True)
        source += " JOIN recognition r ON r.name=p.name"
        where += (" AND " if where else " WHERE ") + "r.features IS NOT NULL"
        order = "visual_distance(r.features), p.name DESC"
    # Keep the count and page on the same short read snapshot; no writes or
    # photo filesystem scans, so the WAL video scanner can keep recording.
    db.execute("BEGIN")
    try:
        total = db.execute("SELECT count(*)" + (source + where if where else " FROM photo"), params).fetchone()[0]
        rows = db.execute("SELECT p.name, coalesce(m.speed, p.speed), m.direction" +
                          source + where + " ORDER BY " + order + " LIMIT ? OFFSET ?",
                          (*params, GALLERY_PAGE_SIZE, page * GALLERY_PAGE_SIZE)).fetchall()
    finally:
        db.rollback()
    links = youtube_links([row[0] for row in rows])
    return {"total": total, "photos": [
        {"name": name, "photo": "/vehicle-photo/" + name, "time": measurement_time(name),
         "speed": speed, "direction": direction, "directionLabel": direction_label(direction),
         "youtube": links.get(name)}
        for name, speed, direction in rows]}


SPEED_BANDS = ("< 30", *(str(speed) for speed in range(30, 66)), "> 65")
# Measurements are stored in whole km/u; round any fractional historical
# values consistently and retain all outliers in the two outer bands.
SPEED_BAND = "min(66, max(29, cast(round(speed) as integer)))"


def minute_passages(db, query):
    """Actual passage counts per minute in the selected Dutch clock hour."""
    raw = query.get("hour", [""])[0]
    if not re.fullmatch(r"[0-9]{1,2}", raw) or not 0 <= int(raw) <= 23:
        raise ValueError("Kies een uur tussen 0 en 23.")
    hour = int(raw)
    clauses, params = date_filters(query, "name")
    local = ZoneInfo("Europe/Amsterdam")

    @lru_cache(maxsize=4096)
    def clock_hour(utc_hour):
        try:
            return datetime.strptime(utc_hour, "%Y%m%dT%H").replace(
                tzinfo=timezone.utc).astimezone(local).hour
        except (ValueError, TypeError):
            return None

    # Evaluate the time zone once per UTC hour, and only group the minute
    # counts for the requested hour. No photo reads or database writes.
    db.create_function("clock_hour", 1, clock_hour, deterministic=True)
    clauses.append("clock_hour(substr(name,1,11)) = ?")
    params.append(hour)
    counts = [[0] * len(DIRECTIONS) for _ in range(60)]
    sql = ("SELECT substr(name,12,2), direction, count(*) FROM measurement WHERE " +
           " AND ".join(clauses) + " GROUP BY 1, 2")
    for minute, direction, count in db.execute(sql, params):
        if re.fullmatch(r"[0-5][0-9]", minute or ""):
            counts[int(minute)][DIRECTIONS.index(direction_label(direction))] += count
    return {"hour": hour, "minutes": [[f"{hour:02d}:{minute:02d}", values]
                                      for minute, values in enumerate(counts)]}


def traffic_statistics(db, query):
    """Aggregate all measurements, including those without a photo, using one read-only query.

    Group UTC hours before converting to Dutch time: this keeps timezone work
    proportional to the number of active hours, not the number of vehicles.
    """
    clauses, params = date_filters(query, "name")
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    # Both aggregates use the same SQLite read snapshot. Keep the histogram
    # separate from the hour aggregation so we never create a group per
    # hour AND speed, which would add unnecessary work on the NAS.
    sql = ("SELECT substr(name,1,11), direction, NULL, count(*), count(speed), "
           "sum(speed), min(speed), max(speed), "
           "count(CASE WHEN speed < 25 THEN 1 END), "
           "count(CASE WHEN speed BETWEEN 25 AND 35 THEN 1 END), "
           "count(CASE WHEN speed > 35 THEN 1 END), "
           "count(CASE WHEN speed > 30 THEN 1 END)"
           " FROM measurement" + where + " GROUP BY 1, 2"
           " UNION ALL SELECT NULL, direction, " + SPEED_BAND + ", 0, count(speed), "
           "NULL, NULL, NULL, 0, 0, 0, 0 FROM measurement"
           + where + (" AND " if where else " WHERE ") + "speed IS NOT NULL GROUP BY 2, 3")
    by_hour = [[0] * len(DIRECTIONS) for _ in range(24)]
    hour_speed = [[[0, 0] for _ in DIRECTIONS] for _ in range(24)]  # measured, sum
    by_weekday = [[0] * len(DIRECTIONS) for _ in range(7)]
    weekday_speed = [[[0, 0] for _ in DIRECTIONS] for _ in range(7)]
    by_band = [[0] * len(DIRECTIONS) for _ in SPEED_BANDS]
    by_direction = [[0, 0, 0] for _ in DIRECTIONS]  # count, measured, sum
    daily = {}
    total = measured = speed_sum = untimed = 0
    low = high = None
    local = ZoneInfo("Europe/Amsterdam")
    legacy_bands = [0, 0, 0]  # exact thresholds for the existing summary metric
    @lru_cache(maxsize=4096)
    def local_hour(hour):
        try:
            return datetime.strptime(hour, "%Y%m%dT%H").replace(tzinfo=timezone.utc).astimezone(local)
        except (ValueError, TypeError):
            return None

    for hour, direction, band, count, n, subtotal, minimum, maximum, *bands in db.execute(sql, params * 2):
        d = DIRECTIONS.index(direction_label(direction))
        if band is not None:
            by_band[band - 29][d] += n
            continue
        total += count
        measured += n
        speed_sum += subtotal or 0
        by_direction[d][0] += count
        by_direction[d][1] += n
        by_direction[d][2] += subtotal or 0
        if n:
            low = minimum if low is None else min(low, minimum)
            high = maximum if high is None else max(high, maximum)
        for i, band_count in enumerate(bands[:3]):
            legacy_bands[i] += band_count
        stamp = local_hour(hour)
        if stamp is None:
            untimed += count
            continue
        day = daily.setdefault(stamp.date(), {"total": 0, "measured": 0, "sum": 0,
            "maximum": None, "over": 0, "hours": [0] * 24, "directions": [0] * 3})
        day["total"] += count
        day["measured"] += n
        day["sum"] += subtotal or 0
        day["over"] += bands[3]
        if maximum is not None:
            day["maximum"] = max(day["maximum"] or maximum, maximum)
        day["hours"][stamp.hour] += count
        day["directions"][d] += count
        by_hour[stamp.hour][d] += count
        hour_speed[stamp.hour][d][0] += n
        hour_speed[stamp.hour][d][1] += subtotal or 0
        by_weekday[stamp.weekday()][d] += count
        weekday_speed[stamp.weekday()][d][0] += n
        weekday_speed[stamp.weekday()][d][1] += subtotal or 0
    def speed_entry(groups):
        count = sum(group[0] for group in groups)
        return {"count": count, "average": sum(group[1] for group in groups) / count if count else None}

    return {
        "total": total, "measured": measured, "average": speed_sum / measured if measured else None,
        "minimum": low, "maximum": high, "untimed": untimed,
        "directions": [[label, aggregate[0]] for label, aggregate in zip(DIRECTIONS, by_direction)],
        "directionSpeeds": [[label, aggregate[2] / aggregate[1] if aggregate[1] else None]
                            for label, aggregate in zip(DIRECTIONS, by_direction)],
        "hourBlocks": [[f"{hour:02d}:00–{hour:02d}:59", counts] for hour, counts in enumerate(by_hour)],
        "hourSpeeds": [{"hour": hour, "all": speed_entry(groups),
                        "out": speed_entry(groups[:1]), "in": speed_entry(groups[1:2])}
                       for hour, groups in enumerate(hour_speed)],
        "weekdays": list(zip((day.capitalize() for day in WEEKDAYS), by_weekday)),
        "weekdaySpeeds": [{"day": day.capitalize(), "all": speed_entry(groups)}
                          for day, groups in zip(WEEKDAYS, weekday_speed)],
        "speedBands": list(zip(SPEED_BANDS, by_band)),
        "bands": legacy_bands,
        "dailyReports": daily_reports(daily),
    }


def daily_reports(daily, now=None):
    """Rebuild findings from aggregates, including backdated and corrected data.

    Never infer completeness from the last measurement: require a fresh,
    successful source-folder scan and no unfinished recordings for that day.
    """
    today = (now or datetime.now(ZoneInfo("Europe/Amsterdam"))).astimezone(ZoneInfo("Europe/Amsterdam")).date()
    queue = video_queue_status()
    blocked = queue.get("pendingDays")
    verified = queue["pending"] is not None and blocked is not None
    reports = []
    for day, data in sorted(daily.items(), reverse=True):
        if day >= today or not verified or day.isoformat() in blocked:
            continue
        total, measured = data["total"], data["measured"]
        peak = max(data["hours"])
        hours = [f"{hour:02d}:00–{hour:02d}:59" for hour, count in enumerate(data["hours"]) if count == peak]
        findings = [f"Er zijn {total} passages geregistreerd."]
        if measured:
            average = data["sum"] / measured
            percentage = 100 * data["over"] / measured
            if data["over"]:
                findings.append(f"{data['over']} van de {measured} snelheidsmetingen ({percentage:.1f}%) lagen boven 30 km/u. "
                                f"De gemiddelde snelheid was {average:.1f} km/u; de hoogste gemeten snelheid {data['maximum']:g} km/u.")
            else:
                findings.append(f"Geen van de {measured} snelheidsmetingen lag boven 30 km/u. "
                                f"Gemiddeld werd {average:.1f} km/u gemeten, met een maximum van {data['maximum']:g} km/u.")
        else:
            findings.append("Er zijn geen geldige snelheidsmetingen; een snelheidsconclusie is niet mogelijk.")
        if len(hours) == 1:
            findings.append(f"Het drukste gemeten uur was {hours[0]} met {peak} passages ({100 * peak / total:.1f}% van het dagtotaal).")
        else:
            findings.append(f"De drukste gemeten uren waren {', '.join(hours)}, elk met {peak} passages.")
        out, inward, unknown = data["directions"]
        if out != inward:
            label = DIRECTIONS[0] if out > inward else DIRECTIONS[1]
            findings.append(f"De meeste passages met bekende richting gingen {label}: {max(out, inward)} tegenover {min(out, inward)} in de andere richting.")
        elif out:
            findings.append(f"Beide rijrichtingen telden evenveel passages: {out} per richting.")
        if unknown:
            findings.append(f"Bij {unknown} passages was de rijrichting onbekend.")
        if total > measured:
            findings.append(f"Voor {total - measured} passages ontbreekt een snelheid.")
        reports.append({"date": day.isoformat(), "title": f"{WEEKDAYS[day.weekday()].capitalize()} {day:%d-%m-%Y}",
                        "paragraphs": findings, "note": "Gebaseerd op geregistreerde passages; dit bewijst geen ononderbroken cameradekking. Laat aangeleverde video's worden automatisch meegenomen."})
    return {"reports": reports, "status": "Dagrapporten verschijnen na afloop van de dag zodra de bijbehorende video's verwerkt zijn."
            if verified else "Afronding nog niet te controleren: de videowachtrij is niet beschikbaar. Rapporten volgen na een geslaagde controle."}


TIMELINE_WINDOWS = {"hour": 1, "day": 14, "week": 12, "month": 12, "year": 10}
TIMELINE_DIRECTIONS = {"all": None, "out": "A-B", "in": "B-A"}
TIMELINE_MAX_POINTS = 186


def timeline_day(raw):
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        raise ValueError("Kies een geldige datum.")
    return date.fromisoformat(raw)


def timeline_floor(day, unit):
    if unit == "week":
        return day - timedelta(days=day.weekday())
    if unit == "month":
        return day.replace(day=1)
    if unit == "year":
        return day.replace(month=1, day=1)
    return day


def timeline_shift(day, unit, count):
    if unit == "week":
        return day + timedelta(weeks=count)
    if unit == "month":
        year, month = divmod(day.year * 12 + day.month - 1 + count, 12)
        return date(year, month + 1, 1)
    if unit == "year":
        return date(day.year + count, 1, 1)
    return day + timedelta(days=count)


def speed_timeline(db, query):
    """Read only the requested range; sum individual speeds before averaging.

    UTC-hour grouping preserves the two distinct hours on the autumn DST day.
    Wider buckets use Dutch calendar dates and ISO weeks (Monday–Sunday).
    """
    def value(key, default=""):
        return query.get(key, [default])[0]

    unit = value("unit", "hour")
    direction = value("direction", "all")
    if unit not in TIMELINE_WINDOWS or direction not in TIMELINE_DIRECTIONS:
        raise ValueError("Ongeldige tijdschaal of rijrichting.")
    local = ZoneInfo("Europe/Amsterdam")
    start_raw, end_raw = value("from"), value("to")
    custom = bool(start_raw or end_raw) or not value("anchor")
    if custom:
        bounds = db.execute("SELECT min(name), max(name) FROM measurement").fetchone()
        def bound_day(raw):
            try:
                return datetime.strptime(raw[:15], "%Y%m%dT%H%M%S").replace(
                    tzinfo=timezone.utc).astimezone(local).date()
            except (TypeError, ValueError):
                return datetime.now(local).date()
        start = timeline_day(start_raw) if start_raw else bound_day(bounds[0])
        last = timeline_day(end_raw) if end_raw else bound_day(bounds[1])
        # A single open bound outside the data still represents an empty period.
        if not end_raw and last < start:
            last = start
        if not start_raw and start > last:
            start = last
        if last < start:
            raise ValueError("De einddatum ligt voor de begindatum.")
        end = last + timedelta(days=1)
        units = list(TIMELINE_WINDOWS)
        while unit != "year":
            if unit == "hour":
                count = (datetime.combine(end, datetime.min.time(), local).astimezone(timezone.utc) -
                         datetime.combine(start, datetime.min.time(), local).astimezone(timezone.utc)).total_seconds() / 3600
            else:
                key, count = timeline_floor(start, unit), 0
                while key < end and count <= TIMELINE_MAX_POINTS:
                    count += 1
                    key = timeline_shift(key, unit, 1)
            if count <= TIMELINE_MAX_POINTS:
                break
            unit = units[units.index(unit) + 1]
    else:
        anchor = timeline_day(value("anchor"))
        size = TIMELINE_WINDOWS[unit]
        end = timeline_shift(timeline_floor(anchor, unit), unit, 1)
        start = timeline_shift(end, unit, -size)
        last = end - timedelta(days=1)

    start_utc = datetime.combine(start, datetime.min.time(), local).astimezone(timezone.utc)
    end_utc = datetime.combine(end, datetime.min.time(), local).astimezone(timezone.utc)
    buckets = {}
    if unit == "hour":
        point_count = int((end_utc - start_utc).total_seconds() // 3600)
        if point_count > TIMELINE_MAX_POINTS:
            raise ValueError("Kies een kortere periode of een grovere tijdschaal (maximaal 186 meetpunten).")
        for i in range(point_count):
            key = start_utc + timedelta(hours=i)
            when = key.astimezone(local)
            label = when.strftime("%H:%M" if start == last else "%d-%m %H:%M")
            # Include the offset/TZ on ambiguous autumn hours.
            detail = when.strftime("%d-%m-%Y %H:%M %Z")
            buckets[key] = {"label": label, "detail": detail, "anchor": when.date().isoformat(),
                            "count": 0, "sum": 0}
    else:
        key = timeline_floor(start, unit)
        while key < end:
            if len(buckets) >= TIMELINE_MAX_POINTS:
                raise ValueError("Kies een kortere periode of een grovere tijdschaal (maximaal 186 meetpunten).")
            after = timeline_shift(key, unit, 1)
            lo, hi = max(start, key), min(last, after - timedelta(days=1))
            if unit == "week":
                iso = key.isocalendar()
                label = f"W{iso.week:02d} · {iso.year}"
            else:
                label = key.strftime({"day": "%d-%m-%Y", "month": "%m/%Y", "year": "%Y"}[unit])
            detail = lo.strftime("%d-%m-%Y")
            if hi != lo:
                detail += " t/m " + hi.strftime("%d-%m-%Y")
            # Zoom into the middle of the visible bucket, not a date outside it.
            focus = lo + timedelta(days=(hi - lo).days // 2)
            buckets[key] = {"label": label, "detail": detail, "anchor": focus.isoformat(),
                            "count": 0, "sum": 0}
            key = after

    params = [start_utc.strftime("%Y%m%dT%H%M%S"), end_utc.strftime("%Y%m%dT%H%M%S")]
    where = "name >= ? AND name < ? AND speed IS NOT NULL"
    if TIMELINE_DIRECTIONS[direction]:
        where += " AND direction = ?"
        params.append(TIMELINE_DIRECTIONS[direction])
    for hour, count, subtotal in db.execute(
            "SELECT substr(name,1,11), count(speed), sum(speed) FROM measurement WHERE " +
            where + " GROUP BY 1", params):
        try:
            utc_hour = datetime.strptime(hour, "%Y%m%dT%H").replace(tzinfo=timezone.utc)
            key = utc_hour if unit == "hour" else timeline_floor(utc_hour.astimezone(local).date(), unit)
        except (ValueError, TypeError):
            continue
        if key in buckets:
            buckets[key]["count"] += count
            buckets[key]["sum"] += subtotal or 0
    points = []
    for row in buckets.values():
        subtotal = row.pop("sum")
        row["average"] = subtotal / row["count"] if row["count"] else None
        points.append(row)
    result = {"unit": unit, "direction": direction, "from": start.isoformat(), "to": last.isoformat(),
              "points": points, "custom": custom}
    if custom:
        span = end - start
        result.update(previous={"from": (start-span).isoformat(), "to": (last-span).isoformat()},
                      next={"from": (start+span).isoformat(), "to": (last+span).isoformat()})
    else:
        result.update(previous={"anchor": (start-timedelta(days=1)).isoformat()},
                      next={"anchor": (timeline_shift(end, unit, TIMELINE_WINDOWS[unit])-timedelta(days=1)).isoformat()})
    return result


def measurement_summary(db):
    count, average = db.execute("SELECT count(*), avg(speed) FROM measurement").fetchone()
    return {"count": count, "average": average}


# The local credential file is outside the static site and survives site updates.
DATA = Path("/data")
ADMIN_FILE = DATA / ".speedcamera-admin.json"
SESSION_TTL = 30 * 60
COOKIE = "speedcamera_session"
AUTH_LOCK = threading.Lock()
LOGIN_SLOT = threading.BoundedSemaphore(1)
SESSIONS = {}
FAILURES = deque(maxlen=30)
YOUTUBE_LOCK = threading.Lock()


def youtube_status():
    root = DATA / "youtube"
    def read(name):
        try:
            return json.loads((root / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
    settings, status = read("settings.json"), read("status.json")
    # Never return the token, OAuth client secret, or resumable session URI.
    recent = [{"video": row.get("video"), "done": bool(row.get("done")), "error": row.get("error")}
              for row in status.get("recent", [])[:10]
              if re.fullmatch(r"[A-Za-z0-9_-]{11}", row.get("video", ""))]
    running = time.time() - status.get("updated", 0) < 120
    return {"channel": "@HanomagLennard", "playlist": "Koningstraat", "threshold": 40,
            "privacy": "unlisted", "enabled": settings.get("enabled") is True,
            "linked": (root / "token.json").is_file(), "worker": running,
            "message": status.get("message", "Uploadtaak nog niet gestart.") if running else "Uploadtaak nog niet gestart of niet bereikbaar.",
            "pending": status.get("pending", 0), "done": status.get("done", 0), "recent": recent}


def youtube_save(action, body):
    root = DATA / "youtube"
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    with YOUTUBE_LOCK:
        if action == "token":
            if not isinstance(body, dict):
                raise ValueError("Kies het koppelbestand youtube-token.json.")
            fields = ("client_id", "client_secret", "refresh_token")
            if any(not isinstance(body.get(key), str) or not 1 <= len(body[key]) <= 4096 for key in fields):
                raise ValueError("Ongeldig koppelbestand. Voer de Google-koppeling opnieuw uit.")
            scopes = body.get("scopes", [])
            if not isinstance(scopes, list) or not all(isinstance(scope, str) for scope in scopes):
                raise ValueError("Ongeldige YouTube-rechten.")
            if not ("https://www.googleapis.com/auth/youtube" in scopes or
                    {"https://www.googleapis.com/auth/youtube.force-ssl", "https://www.googleapis.com/auth/youtube.readonly"} <= set(scopes)):
                raise ValueError("Rechten voor kanaalcontrole en afspeellijsten ontbreken. Koppel opnieuw.")
            # Only known credential fields; never accept arbitrary token/API endpoints.
            value = {key: body[key] for key in fields}
            value["scopes"] = scopes
            path = root / "token.json"
        else:
            if not isinstance(body, dict) or type(body.get("enabled")) is not bool:
                raise ValueError("Kies uploads aan of uit.")
            path = root / "settings.json"
            value = json.loads(path.read_text()) if path.exists() else {}
            if body["enabled"] and not (root / "token.json").is_file():
                raise ValueError("Koppel eerst het YouTube-kanaal.")
            value["enabled"] = body["enabled"]
            if body["enabled"] and not value.get("since"):
                value["since"] = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        with tempfile.NamedTemporaryFile(mode="w", dir=root, delete=False) as file:
            json.dump(value, file)
        try:
            os.chmod(file.name, 0o600)
            os.replace(file.name, path)
        finally:
            Path(file.name).unlink(missing_ok=True)
    return youtube_status()


def password_digest(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 600_000)


def set_password(password):
    if not 15 <= len(password) <= 256 or not password.strip():
        raise ValueError("Gebruik een wachtwoord van 15 tot en met 256 tekens.")
    salt = secrets.token_bytes(16)
    record = {"salt": salt.hex(), "digest": password_digest(password, salt).hex()}
    with tempfile.NamedTemporaryFile(mode="w", dir=ADMIN_FILE.parent, delete=False) as tmp:
        json.dump(record, tmp)
    try:
        os.replace(tmp.name, ADMIN_FILE)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def configure_admin():
    if not sys.stdin.isatty():
        sys.exit("Open een interactieve terminal van de websitecontainer.")
    password = getpass.getpass("Nieuw beheerderswachtwoord (minimaal 15 tekens): ")
    if password != getpass.getpass("Herhaal het wachtwoord: "):
        sys.exit("De wachtwoorden verschillen. Er is niets gewijzigd.")
    try:
        set_password(password)
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
    print("Beheerderswachtwoord opgeslagen. Je kunt nu inloggen via Beheer.")


def credentials():
    try:
        record = json.loads(ADMIN_FILE.read_text(encoding="utf-8"))
        salt, digest = bytes.fromhex(record["salt"]), bytes.fromhex(record["digest"])
        if len(salt) == 16 and len(digest) == 32:
            return salt, digest
    except (OSError, KeyError, ValueError, TypeError):
        pass
    return None


def start_session(address, password):
    if not LOGIN_SLOT.acquire(blocking=False):
        return 429, "Probeer het over enkele seconden opnieuw."
    try:
        record = credentials()
        if record is None:
            return 503, "Beheer is vergrendeld. Stel eerst op de NAS een beheerderswachtwoord in."
        now = time.monotonic()
        while FAILURES and FAILURES[0][0] <= now - 300:
            FAILURES.popleft()
        if len(FAILURES) >= 30 or sum(ip == address for _, ip in FAILURES) >= 5:
            return 429, "Te veel pogingen. Wacht vijf minuten."
        salt, expected = record
        if not secrets.compare_digest(password_digest(password, salt), expected):
            FAILURES.append((now, address))
            return 401, "Wachtwoord onjuist."
        token = secrets.token_urlsafe(32)
        with AUTH_LOCK:
            for key, (deadline, old_salt) in list(SESSIONS.items()):
                if deadline <= now or old_salt != salt:
                    del SESSIONS[key]
            if len(SESSIONS) >= 16:
                del SESSIONS[next(iter(SESSIONS))]
            SESSIONS[token] = (now + SESSION_TTL, salt)
        return 200, token
    finally:
        LOGIN_SLOT.release()


class Handler(BaseHTTPRequestHandler):
    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        super().end_headers()

    def session_token(self):
        cookies = SimpleCookie()
        try:
            cookies.load(self.headers.get("Cookie", ""))
            return cookies[COOKIE].value
        except (CookieError, KeyError):
            return ""

    def is_admin(self):
        token = self.session_token()
        with AUTH_LOCK:
            session = SESSIONS.get(token)
            if not session:
                return False
            deadline, salt = session
            record = credentials()
            if time.monotonic() >= deadline or not record or record[0] != salt:
                SESSIONS.pop(token, None)
                return False
            return True

    def session_cookie(self, token):
        secure = "; Secure" if self.headers.get("Origin", "").startswith("https://") else ""
        age = SESSION_TTL if token else 0
        return f"{COOKIE}={token}; Path=/admin/; Max-Age={age}; HttpOnly; SameSite=Strict{secure}"

    def login(self):
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 4096 or self.headers.get_content_type() != "application/json":
                raise ValueError()
            password = json.loads(self.rfile.read(size))["password"]
            if not isinstance(password, str) or not 1 <= len(password) <= 256:
                raise ValueError()
            password.encode("utf-8")
        except (ValueError, TypeError, KeyError, RecursionError):
            return self.reply(400, {"message": "Vul een geldig wachtwoord in."})
        code, result = start_session(self.client_address[0], password)
        if code != 200:
            return self.reply(code, {"message": result})
        return self.reply(200, {"ok": True}, self.session_cookie(result))

    def asset(self, name, mime, public_page=False):
        try:
            data = (ROOT / name).read_bytes()
        except OSError:
            return self.send_error(404)
        if public_page:
            data = re.sub(rb"<!--admin-->.*?<!--/admin-->", b"", data, flags=re.S)
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        route = urlsplit(self.path)
        # Explicit public routes only. No directory listing or filesystem fallback.
        if route.path in ("/", "/index.html"):
            return self.asset("index.html", "text/html; charset=utf-8", public_page=True)
        if route.path == "/app.js":
            return self.asset("app.js", "text/javascript; charset=utf-8")
        if route.path == "/video-queue":
            return self.reply(200, video_queue_status())
        if route.path.startswith("/admin/"):
            if not self.is_admin():
                if route.path == "/admin/":
                    self.send_response(303)
                    self.send_header("Location", "/#beheer")
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    return
                return self.reply(401, {"message": "Log in bij Beheer."})
            if route.path == "/admin/":
                return self.asset("index.html", "text/html; charset=utf-8")
            if route.path == "/admin/sample.jpg":
                return self.asset("sample.jpg", "image/jpeg")
        if route.path in ("/gallery", "/statistics", "/speed-timeline", "/minute-passages"):
            database = Path(os.environ.get("MEASUREMENT_DB", "/data/foto-index.sqlite"))
            query = parse_qs(route.query)
            if not database.is_file():
                if route.path == "/gallery":
                    return self.reply(200, {"photos": [], "total": 0})
                with closing(sqlite3.connect(":memory:")) as empty:
                    empty.execute("CREATE TABLE measurement(name TEXT, speed INTEGER, direction TEXT)")
                    try:
                        if route.path == "/minute-passages":
                            result = minute_passages(empty, query)
                        elif route.path == "/speed-timeline":
                            result = speed_timeline(empty, query)
                        else:
                            result = traffic_statistics(empty, {})
                        return self.reply(200, result)
                    except (ValueError, OverflowError) as error:
                        return self.reply(400, {"message": str(error)})
            try:
                page = max(0, min(1000000, int(query.get("page", ["0"])[0])))
                with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
                    if route.path == "/gallery":
                        result = gallery_page(db, query, page)
                        return self.reply(200, result)
                    if route.path == "/speed-timeline":
                        return self.reply(200, speed_timeline(db, query))
                    if route.path == "/minute-passages":
                        return self.reply(200, minute_passages(db, query))
                    return self.reply(200, traffic_statistics(db, query))
            except (ValueError, OverflowError) as error:
                return self.reply(400, {"message": str(error)})
            except (OSError, sqlite3.Error) as error:
                return self.reply(503, {"message": "Gegevens tijdelijk niet beschikbaar."})
        if self.path.startswith("/vehicle-photo/"):
            name = self.path.removeprefix("/vehicle-photo/")
            if not re.fullmatch(r"\d{8}T\d{12}Z-[0-9a-f]{8}\.jpg", name):
                return self.send_error(404)
            path = (DATA / "fotos") / name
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
        if route.path == "/admin/calibration":
            path = DATA / "metingen.json"
            values = json.loads(path.read_text()) if path.exists() else {}
            return self.reply(200, {"points": values.get("1", {}).get("points"), "meters": 11.6,
                                    "preview": (ROOT / "sample.jpg").is_file()})
        if route.path in ("/summary", "/admin/measurements"):
            database = Path(os.environ.get("MEASUREMENT_DB", "/data/foto-index.sqlite"))
            if not database.is_file():
                empty = {"summary": {"count": 0, "average": None}}
                if route.path == "/admin/measurements":
                    empty["measurements"] = []
                return self.reply(200, empty)
            try:
                with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)) as connection:
                    summary = measurement_summary(connection)
                    if route.path == "/summary":
                        return self.reply(200, {"summary": summary})
                    rows = connection.execute(
                        "SELECT name, speed, direction FROM measurement ORDER BY name DESC LIMIT 50"
                    ).fetchall()
                return self.reply(200, {"summary": summary, "measurements": [
                    {"time": measurement_time(row[0]), "speed": row[1], "direction": row[2], "directionLabel": direction_label(row[2]),
                     "photo": "/vehicle-photo/" + row[0] if re.fullmatch(r"\d{8}T\d{12}Z-[0-9a-f]{8}\.jpg", row[0]) and ((DATA / "fotos") / row[0]).is_file() else None} for row in rows
                ]})
            except sqlite3.Error as error:
                return self.reply(503, {"message": "Metingen tijdelijk niet beschikbaar."})
        if route.path == "/admin/version":
            path = ROOT / "version.json"
            return self.reply(200, json.loads(path.read_text()) if path.exists() else {"commit": "onbekend"})
        if route.path == "/admin/youtube":
            return self.reply(200, youtube_status())
        return self.send_error(404)

    def do_POST(self):
        host = self.headers.get("Host", "")
        if not host or self.headers.get("Origin") not in ("http://" + host, "https://" + host):
            return self.reply(403, {"message": "Ongeldige herkomst."})
        if self.path == "/admin/login":
            return self.login()
        if not self.is_admin():
            return self.reply(401, {"message": "Log in bij Beheer."})
        if self.path == "/admin/logout":
            with AUTH_LOCK:
                SESSIONS.pop(self.session_token(), None)
            return self.reply(200, {"ok": True}, self.session_cookie(""))
        if self.path == "/admin/photo-labels":
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 2048 or self.headers.get_content_type() != "application/json":
                    raise ValueError()
                body = json.loads(self.rfile.read(size))
                name, vehicle, color = body["name"], body["vehicle"], body["color"]
                learn = body.get("learn", False)
                if (not isinstance(name, str) or not re.fullmatch(r"\d{8}T\d{12}Z-[0-9a-f]{8}\.jpg", name)
                        or vehicle not in VEHICLES or color not in COLORS or type(learn) is not bool):
                    raise ValueError()
                database = Path(os.environ.get("MEASUREMENT_DB", "/data/foto-index.sqlite"))
                with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=rw", uri=True, timeout=5)) as db, db:
                    if not db.execute("UPDATE photo SET vehicle=?, color=? WHERE name=?", (vehicle, color, name)).rowcount:
                        return self.reply(404, {"message": "Foto ontbreekt."})
                    trained = False
                    if learn:
                        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='recognition'").fetchone():
                            raise ValueError()
                        trained = bool(db.execute("UPDATE recognition SET vehicle=?, color=? WHERE name=?",
                            (None if vehicle == "Onbekend" else vehicle,
                             None if color == "Onbekend" else color, name)).rowcount)
                        if not trained:
                            raise ValueError()
                return self.reply(200, {"message": "Labels opgeslagen." + (" Voorbeeld voor nieuwe foto's opgeslagen." if trained else ""), "learned": trained})
            except (ValueError, KeyError, TypeError, sqlite3.Error):
                return self.reply(400, {"message": "Opslaan mislukt. Controleer de labels; leren vereist een foto met opgeslagen herkenningskenmerken."})
        if self.path == "/admin/youtube-passage":
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 1024 or self.headers.get_content_type() != "application/json":
                    raise ValueError()
                name = json.loads(self.rfile.read(size))["name"]
                if not isinstance(name, str) or not re.fullmatch(r"\d{8}T\d{12}Z-[0-9a-f]{8}\.jpg", name):
                    raise ValueError()
                if not (DATA / "fotos" / name).is_file():
                    return self.reply(404, {"message": "Foto ontbreekt."})
                database = Path(os.environ.get("MEASUREMENT_DB", "/data/foto-index.sqlite"))
                if not database.is_file():
                    return self.reply(404, {"message": "Meting ontbreekt."})
                with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                    speed = db.execute("""SELECT coalesce(m.speed,p.speed) FROM photo p
                        LEFT JOIN measurement m ON m.name=p.name WHERE p.name=?""", (name,)).fetchone()
                if not speed or speed[0] is None:
                    return self.reply(409, {"message": "Bij deze foto ontbreekt een snelheid."})
                root = DATA / "youtube"
                if not (root / "token.json").is_file():
                    return self.reply(409, {"message": "Koppel eerst het YouTube-kanaal bij Beheer."})
                requests = root / "requests"
                requests.mkdir(parents=True, exist_ok=True, mode=0o700)
                (requests / name).touch(mode=0o600, exist_ok=True)
                return self.reply(202, {"message": "Passage toegevoegd aan de uploadwachtrij."})
            except (ValueError, KeyError, TypeError, OSError):
                return self.reply(400, {"message": "Passage kon niet worden toegevoegd."})
        if self.path in ("/admin/youtube", "/admin/youtube-token"):
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 32768 or self.headers.get_content_type() != "application/json":
                    raise ValueError("Ongeldig koppelbestand of instelling.")
                body = json.loads(self.rfile.read(size))
                return self.reply(200, youtube_save("token" if self.path.endswith("-token") else "settings", body))
            except (ValueError, KeyError, TypeError, RecursionError, OSError):
                return self.reply(400, {"message": "Koppelen of opslaan mislukt. Controleer het koppelbestand en de YouTube-rechten."})
        if self.path == "/admin/calibration":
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
                path = DATA / "metingen.json"
                values = json.loads(path.read_text()) if path.exists() else {}
                values["1"] = {"points": points, "meters": 11.6}
                temporary = path.with_suffix(".json.tmp")
                temporary.write_text(json.dumps(values), encoding="utf-8")
                os.replace(temporary, path)
                return self.reply(200, {"message": "Meetpunten opgeslagen: A-B = 11,6 meter."})
            except (ValueError, KeyError, TypeError, OSError) as error:
                return self.reply(400, {"message": str(error)})
        if self.path != "/admin/github-update":
            return self.send_error(404)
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

    def reply(self, code, value, cookie=None):
        data = json.dumps(value).encode()
        self.send_response(code)
        if cookie is not None:
            self.send_header("Set-Cookie", cookie)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    if sys.argv[1:] == ["--set-password"]:
        configure_admin()
    else:
        threading.Thread(target=video_queue_loop, daemon=True).start()
        ThreadingHTTPServer(("0.0.0.0", 8765), Handler).serve_forever()



