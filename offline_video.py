"""Local video ingestion. No network calls, downloads or real-time frame dropping."""
import hashlib
import json
import math
import os
import re
import threading
import time
from pathlib import Path
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo



# Date in the recording filename is authoritative; never use FTP mtime.
def filename_time(path):
    match = re.search(r'(?<!\d)(\d{8})[T_ -]?(\d{6})(Z)?(?!\d)', Path(path).stem, re.I)
    if not match:
        raise ValueError('Geen herkenbare opnametijd in de videobestandsnaam.')
    try:
        stamp = datetime.strptime(match[1] + match[2], '%Y%m%d%H%M%S')
    except ValueError as error:
        raise ValueError('Ongeldige opnametijd in de videobestandsnaam.') from error
    zone = timezone.utc if match[3] else ZoneInfo('Europe/Amsterdam')
    return stamp.replace(tzinfo=zone).astimezone(timezone.utc)


REBUILD_MIGRATION = 'filename-time-rebuild-20261229-v1'


def clear_old_measurements_once(app):
    """Erase only derived measurement data, once per existing data volume.

    The caller must have verified the calibration, a readable video source and
    the recognition model. Original videos and calibration are never touched.
    If interrupted before the marker commits, repeat cleanup before importing.
    """
    with app.PHOTO_LOCK:
        if app.archive.execute('SELECT 1 FROM migration WHERE name=?', (REBUILD_MIGRATION,)).fetchone():
            return False
        photos = app.ROOT / 'fotos'
        if photos.is_symlink() or not photos.is_dir():
            raise ValueError('Ongeldige fotomap; archief niet gewist.')
        # Only the managed gallery directory is cleared. Stream entries rather
        # than building a potentially huge list on the NAS.
        with os.scandir(photos) as entries:
            for entry in entries:
                if entry.is_file(follow_symlinks=False) or entry.is_symlink():
                    os.unlink(entry.path)
        with app.archive:
            for table in ('video_file', 'video_passage', 'video_source', 'measurement', 'photo', 'recognition'):
                app.archive.execute('DELETE FROM ' + table)
            app.archive.execute('INSERT INTO migration VALUES (?)', (REBUILD_MIGRATION,))
        app.archive.execute('PRAGMA wal_checkpoint(PASSIVE)')
        return True

def video_options(value, validate):
    config = validate(value)
    if abs(config['points'][0][0] - config['points'][1][0]) < 20:
        raise ValueError('Meetpunten moeten horizontaal minstens 20 beeldpixels verschillen.')
    channel = value['channel']
    if type(channel) is not int or not 1 <= channel <= 64:
        raise ValueError('Ongeldig kanaal.')
    start = datetime.fromisoformat(value['start'])
    if start.tzinfo is None:
        raise ValueError('Opnametijd moet een tijdzone bevatten.')
    if type(value.get('merge', False)) is not bool:
        raise ValueError('Ongeldige aanvuloptie.')
    return config, channel, start.astimezone(timezone.utc), value.get('merge', False)


class VideoImport:
    def __init__(self, app):
        self.app = app
        self.lock = threading.Lock()
        self.cancel = threading.Event()
        self.state = {'state': 'idle'}
        self.busy = False
        with app.PHOTO_LOCK, app.archive:
            app.archive.execute('''CREATE TABLE IF NOT EXISTS video_passage (
                source TEXT NOT NULL, offset_us INTEGER NOT NULL, name TEXT NOT NULL,
                PRIMARY KEY(source, offset_us))''')
            app.archive.execute('''CREATE TABLE IF NOT EXISTS video_source (
                source TEXT PRIMARY KEY, config TEXT NOT NULL, channel INTEGER NOT NULL,
                start TEXT NOT NULL)''')
            app.archive.execute('''CREATE TABLE IF NOT EXISTS video_file (
                path TEXT NOT NULL, channel INTEGER NOT NULL, size INTEGER NOT NULL,
                mtime_ns INTEGER NOT NULL, source TEXT NOT NULL,
                PRIMARY KEY(path, channel))''')

    def update(self, **values):
        with self.lock:
            self.state.update(values)

    def status(self):
        with self.lock:
            return {**self.state, 'available': self.app.recognition is not None}

    def folder_config(self, channel):
        a = self.app
        if a.recognition is None:
            raise ValueError('Voertuigmodel ontbreekt.')
        config = a.load_json(a.ROOT / 'metingen.json', {}).get(str(channel))
        if not config:
            raise ValueError(f'Geen meetinstelling voor kanaal {channel}.')
        config = a.calibration(config)
        expected = float(os.environ.get('VIDEO_METERS', '11.6'))
        if abs(config['meters'] - expected) > 0.001:
            raise ValueError(f'Meetafstand is {config["meters"]} m; verwacht {expected} m. A en B blijven ongewijzigd.')
        if abs(config['points'][0][0] - config['points'][1][0]) < 20:
            raise ValueError('Meetpunten liggen te dicht bij elkaar.')
        return config

    def import_path(self, path, channel=1, start=None, merge=False):
        """Process one stable local recording synchronously; return True when done."""
        a = self.app
        path = Path(path)
        # Reserve the worker before hashing (never hash a queue while busy).
        with self.lock:
            if self.busy:
                return False
            self.busy = True
            self.cancel.clear()
        try:
            config = self.folder_config(channel)
            start = filename_time(path) if start is None else start.astimezone(timezone.utc)
            stat = path.stat()
            key = str(path.resolve())
            config_json = json.dumps(config, sort_keys=True)
            fingerprint = (stat.st_size, stat.st_mtime_ns)
            with a.PHOTO_LOCK, a.archive:
                known = a.archive.execute("""SELECT 1 FROM video_file f JOIN video_source s ON s.source=f.source
                    WHERE f.path=? AND f.channel=? AND f.size=? AND f.mtime_ns=? AND s.start=? AND s.config=?""",
                    (key, channel, *fingerprint, start.isoformat(), config_json)).fetchone()
            if known:
                return True
            digest = hashlib.sha256()
            with path.open('rb') as source_file:
                for block in iter(lambda: source_file.read(1024 * 1024), b''):
                    digest.update(block)
            after = path.stat()
            if (after.st_size, after.st_mtime_ns) != fingerprint:
                raise ValueError('Video wordt nog geschreven; later opnieuw proberen.')
            source = hashlib.sha256((digest.hexdigest() + '|' + str(channel) + '|' +
                                     start.isoformat()).encode()).hexdigest()
            with a.PHOTO_LOCK, a.archive:
                previous = a.archive.execute('SELECT config FROM video_source WHERE source=?', (source,)).fetchone()
            if previous and previous[0] != config_json:
                raise ValueError('Opname is al met een andere kalibratie verwerkt.')
            if not previous:
                self.update(state='processing', source=path.name, received=0, size=stat.st_size,
                            frames=0, seconds=0, added=0, matched=0, repeated=0, photos=0, without_photo=0,
                            error=None)
                self.process(path, source, (config, channel, start, merge), False)
                if self.status()['state'] != 'done':
                    raise RuntimeError(self.status().get('error') or self.status()['state'])
            # Record completed sources only after decoding succeeds. A hard
            # restart can safely reprocess a partial video and skip its saved passages.
            after = path.stat()
            if (after.st_size, after.st_mtime_ns) != fingerprint:
                raise ValueError('Video is tijdens verwerking gewijzigd; controleer de bron.')
            with a.PHOTO_LOCK, a.archive:
                a.archive.execute('INSERT OR IGNORE INTO video_source VALUES (?,?,?,?)',
                                  (source, config_json, channel, start.isoformat()))
                a.archive.execute('INSERT OR REPLACE INTO video_file VALUES (?,?,?,?,?)',
                                  (key, channel, *fingerprint, source))
            return True
        finally:
            with self.lock:
                self.busy = False

    def upload(self, handler):
        a = self.app
        try:
            options = json.loads(handler.headers.get('X-Video-Options', '{}'))
            parsed = video_options(options, a.calibration)
            size = int(handler.headers.get('Content-Length', '0'))
            if not 0 < size <= 20 * 1024**3:
                raise ValueError('Kies een video van maximaal 20 GB.')
            if a.recognition is None:
                raise ValueError('Voertuigmodel ontbreekt. Plaats de lokale modellen en herstart.')
        except (ValueError, KeyError, TypeError) as error:
            return handler.reply(json.dumps({'error': str(error)}).encode(), 'application/json', 400)
        with self.lock:
            if self.busy:
                return handler.reply(b'{"error":"Er wordt al een video verwerkt."}', 'application/json', 409)
            self.busy = True
            self.cancel.clear()
            self.state = dict(state='upload', received=0, size=size, frames=0, seconds=0,
                              added=0, matched=0, repeated=0, photos=0, without_photo=0)
        # Fixed server-generated path: never trust a client filesystem path or filename.
        path = a.ROOT / 'video-import.part'
        try:
            digest = hashlib.sha256()
            handler.connection.settimeout(120)
            with path.open('wb') as output:
                remaining = size
                while remaining:
                    if self.cancel.is_set():
                        raise ValueError('Upload gestopt.')
                    block = handler.rfile.read(min(1024 * 1024, remaining))
                    if not block:
                        raise ValueError('Upload afgebroken; probeer opnieuw.')
                    output.write(block)
                    digest.update(block)
                    remaining -= len(block)
                    self.update(received=size - remaining)
            source = hashlib.sha256((digest.hexdigest() + '|' + str(parsed[1]) + '|' +
                                     parsed[2].isoformat()).encode()).hexdigest()
            config_json = json.dumps(parsed[0], sort_keys=True)
            with a.PHOTO_LOCK, a.archive:
                previous = a.archive.execute('SELECT config FROM video_source WHERE source=?', (source,)).fetchone()
                if previous and previous[0] != config_json:
                    raise ValueError('Deze opname is eerder met andere meetpunten/afstand verwerkt. '
                                     'Gebruik de oorspronkelijke kalibratie om dubbelen te voorkomen.')
                a.archive.execute('INSERT OR IGNORE INTO video_source VALUES (?,?,?,?)',
                                  (source, config_json, parsed[1], parsed[2].isoformat()))
            self.update(state='processing')
            threading.Thread(target=self.process, args=(path, source, parsed), daemon=True).start()
        except Exception as error:
            path.unlink(missing_ok=True)
            self.update(state='error', error=str(error))
            with self.lock:
                self.busy = False
            handler.close_connection = True
            return handler.reply(json.dumps({'error': str(error)}).encode(), 'application/json', 400)
        return handler.reply(b'{"state":"processing"}', 'application/json', 202)

    def process(self, path, source, options, remove_source=True):
        a = self.app
        config, channel, start, merge = options
        started = last_report = time.perf_counter()
        timings = dict(decode=0., prepare=0., recognition=0., tracking=0., save=0.)
        count = 0
        elapsed_video = 0.
        decoder = {}
        try:
            tracker = a.VehicleTracker(config['points'], a.recognition.motion)
            light = a.LightMode()
            first = previous = None
            # A file object prevents FFmpeg interpreting client data as a remote URL.
            with path.open('rb') as file, a.av.open(file, options={'protocol_whitelist': 'file,pipe'}) as container:
                if not container.streams.video:
                    raise ValueError('Het bestand bevat geen videobeeld.')
                stream = container.streams.video[0]
                # Bound decoder buffers on QNAP; all frames and their PTS remain intact.
                stream.thread_count = max(1, min(4, int(os.environ.get('VIDEO_DECODE_THREADS', '2'))))
                # Decode independent frames concurrently; still consume every frame
                # in presentation order with its original PTS. Keep SLICE as a rollback.
                thread_type = os.environ.get('VIDEO_DECODE_THREAD_TYPE', 'AUTO').strip().upper()
                if thread_type not in ('AUTO', 'FRAME', 'SLICE'):
                    raise ValueError('VIDEO_DECODE_THREAD_TYPE moet AUTO, FRAME of SLICE zijn.')
                stream.thread_type = thread_type
                decoder = {'thread_type': thread_type, 'threads': stream.thread_count}
                duration = float(stream.duration * stream.time_base) if stream.duration else None
                self.update(duration=duration)
                previous_end = time.perf_counter()
                for frame in container.decode(stream):
                    tick = time.perf_counter()
                    timings['decode'] += tick - previous_end
                    if self.cancel.is_set():
                        break
                    if frame.pts is None or frame.time_base is None:
                        raise ValueError('Videotijdstempels ontbreken; snelheid kan niet betrouwbaar worden berekend.')
                    stamp = float(frame.pts * frame.time_base)
                    if not math.isfinite(stamp) or (previous is not None and stamp <= previous):
                        raise ValueError('Videotijdstempels lopen niet op. Gebruik de originele opname.')
                    first = stamp if first is None else first
                    previous = stamp
                    elapsed_video = stamp - first
                    image = frame.reformat(width=800, height=600, format='rgb24').to_image()
                    after = time.perf_counter()
                    timings['prepare'] += after - tick
                    tick = after
                    detections, dark, person = a.recognition.traffic(image, config['points'], light, elapsed_video)
                    after = time.perf_counter()
                    timings['recognition'] += after - tick
                    tick = after
                    passages = tracker.update(elapsed_video, detections, frame, dark, person,
                                              a.recognition.np.asarray(image.convert('L')))
                    after = time.perf_counter()
                    timings['tracking'] += after - tick
                    tick = after
                    for index, (elapsed, direction, selection) in enumerate(passages):
                        self.save(source, elapsed_video + index / 1_000_000, config, channel, start,
                                  elapsed, direction, selection, dark, merge)
                    after = time.perf_counter()
                    timings['save'] += after - tick
                    count += 1
                    # Status polling does not need a lock acquisition for every frame.
                    if after - last_report >= .5:
                        self.update(frames=count, seconds=round(elapsed_video, 2))
                        last_report = after
                    previous_end = time.perf_counter()
                if not count and not self.cancel.is_set():
                    raise ValueError('Geen leesbare videobeelden gevonden.')
            self.update(state='cancelled' if self.cancel.is_set() else 'done')
        except Exception as error:
            self.update(state='error', error=f'{type(error).__name__}: {error}')
            if not remove_source:
                with a.PHOTO_LOCK, a.archive:
                    a.archive.execute('DELETE FROM video_source WHERE source=?', (source,))
        finally:
            wall = time.perf_counter() - started
            performance = {'wall_seconds': round(wall, 6),
                           'frames_per_second': round(count / wall, 2) if wall > 0 else None,
                           'stages_seconds': {key: round(value, 6) for key, value in timings.items()},
                           'decoder': decoder}
            self.update(frames=count, seconds=round(elapsed_video, 2), performance=performance)
            try:
                print('Videoanalyse-profiel: ' + json.dumps({'frames': count, **performance}), flush=True)
            except OSError:
                pass  # A closed log pipe must not interrupt cleanup or retain the worker lock.
            if remove_source:
                path.unlink(missing_ok=True)
            with self.lock:
                self.busy = False

    def save(self, source, seconds, config, channel, start, elapsed, direction, selection, dark, merge):
        a = self.app
        offset = round(seconds * 1_000_000)
        now = start + timedelta(microseconds=offset)
        speed = round(config['meters'] * 3.6 / elapsed)
        name = now.strftime('%Y%m%dT%H%M%S%fZ') + '-' + hashlib.sha256(
            f'{source}:{offset}'.encode()).hexdigest()[:8] + '.jpg'
        matched = False
        with a.PHOTO_LOCK, a.archive:
            existing = a.archive.execute('SELECT name FROM video_passage WHERE source=? AND offset_us=?',
                                         (source, offset)).fetchone()
            if existing:
                self.update(repeated=self.status()['repeated'] + 1)
                return
            if merge:
                # Conservative, one-to-one matching. Never merge two passages from this import.
                low = (now - timedelta(seconds=.5)).strftime('%Y%m%dT%H%M%S%fZ')
                high = (now + timedelta(seconds=.5)).strftime('%Y%m%dT%H%M%S%fZ') + '~'
                candidates = a.archive.execute('''SELECT m.name FROM measurement m
                    WHERE m.name BETWEEN ? AND ? AND m.channel=? AND m.direction=?
                    AND abs(m.speed - ?) <= ?
                    AND NOT EXISTS (SELECT 1 FROM video_passage v WHERE v.name=m.name)
                    ORDER BY m.name''', (low, high, channel, direction, speed, max(3, speed * .1))).fetchall()
                # Ambiguous matches remain separate for manual review.
                if len(candidates) == 1:
                    name = candidates[0]['name']
                    matched = True
            a.archive.execute('''INSERT OR IGNORE INTO measurement
                (name,speed,channel,direction,photo_status,dark) VALUES (?,?,?,?,?,?)''',
                (name, speed, channel, direction, 'pending', int(dark)))
            has_photo = a.archive.execute('SELECT 1 FROM photo WHERE name=?', (name,)).fetchone()
            if matched:
                # Keep the existing measurement and its photo annotation consistent.
                speed = a.archive.execute('SELECT speed FROM measurement WHERE name=?', (name,)).fetchone()[0]
                now = datetime.strptime(name[:21], '%Y%m%dT%H%M%S%f').replace(tzinfo=timezone.utc)
        status = 'person' if selection is None else 'pending'
        if not has_photo and selection is not None:
            status = a.save_photo(selection, config, (elapsed, direction), channel, now, name, speed)
        with a.PHOTO_LOCK, a.archive:
            if not has_photo:
                a.archive.execute('UPDATE measurement SET photo_status=? WHERE name=?', (status, name))
            a.archive.execute('INSERT INTO video_passage VALUES (?,?,?)', (source, offset, name))
        values = self.status()
        field = 'matched' if matched else 'added'
        self.update(**{field: values[field] + 1,
                       'photos': values['photos'] + int(not has_photo and status.startswith('saved')),
                       'without_photo': values['without_photo'] + int(not has_photo and not status.startswith('saved'))})


