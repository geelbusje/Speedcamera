"""Optional, isolated YouTube worker. The measurement database is always read-only."""
import hashlib
import json
import math
import os
import re
import sqlite3
import tempfile
import time
from contextlib import closing
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo

CHANNEL = '@HanomagLennard'
PLAYLIST = 'Koningstraat'
SCOPES = ['https://www.googleapis.com/auth/youtube.force-ssl',
          'https://www.googleapis.com/auth/youtube.readonly']
API = 'https://www.googleapis.com/youtube/v3/'
UPLOAD = 'https://www.googleapis.com/upload/youtube/v3/'
PHOTO_NAME = re.compile(r'\d{8}T\d{12}Z-[0-9a-f]{8}\.jpg')
THUMBNAIL_MAX_BYTES = 50 * 1024 * 1024  # YouTube thumbnails.set, non-Movies category.
VIDEO_QUALITY = {'preset': 'veryfast', 'crf': '16'}
AUTO_UPLOAD_MIN_SPEED = 40


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return default


def private_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as file:
        json.dump(value, file)
    try:
        os.chmod(file.name, 0o600)
        os.replace(file.name, path)
    finally:
        Path(file.name).unlink(missing_ok=True)


class UploadError(Exception):
    """Only messages safe to display in the admin UI belong in this exception."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class YouTube:
    def __init__(self, token_file):
        self.token_file = token_file
        self.access = None
        self.expires = 0
        self.opener = build_opener(NoRedirect())

    def request(self, url, method='GET', data=None, headers=None, raw=False):
        # Never forward OAuth credentials to a redirect or an untrusted upload URL.
        parsed = urlsplit(url)
        if parsed.scheme != 'https' or parsed.netloc not in ('www.googleapis.com', 'oauth2.googleapis.com'):
            raise UploadError('Ongeldig YouTube-adres.')
        request = Request(url, data=data, method=method, headers=headers or {})
        try:
            with self.opener.open(request, timeout=60) as response:
                body = response.read(4 * 1024 * 1024)
                return (response.status, response.headers, body) if raw else json.loads(body)
        except HTTPError as error:
            if raw and error.code == 308:
                return 308, error.headers, b''
            reason = ''
            try:
                reason = json.loads(error.read(65536))['error']['errors'][0]['reason']
            except (ValueError, KeyError, TypeError, IndexError):
                pass
            if not isinstance(reason, str) or not re.fullmatch(r'[A-Za-z0-9_]{1,80}', reason):
                reason = ''
            raise UploadError(f'YouTube HTTP {error.code}' + (': ' + reason if reason else '')) from None

    def auth(self):
        if time.monotonic() >= self.expires:
            token = read_json(self.token_file)
            if not token:
                raise UploadError('Koppel eerst het YouTube-kanaal.')
            result = self.request('https://oauth2.googleapis.com/token', 'POST', urlencode({
                'client_id': token['client_id'], 'client_secret': token['client_secret'],
                'refresh_token': token['refresh_token'], 'grant_type': 'refresh_token',
            }).encode(), {'Content-Type': 'application/x-www-form-urlencoded'})
            self.access = result['access_token']
            self.expires = time.monotonic() + max(0, int(result.get('expires_in', 3600)) - 120)
        return {'Authorization': 'Bearer ' + self.access}

    def api(self, resource, query=None, body=None):
        headers = self.auth()
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers['Content-Type'] = 'application/json; charset=utf-8'
        return self.request(API + resource + '?' + urlencode(query or {}),
                            'POST' if data is not None else 'GET', data, headers)

    def verify_channel(self):
        target = self.api('channels', {'part': 'id', 'forHandle': CHANNEL}).get('items', [])
        own = self.api('channels', {'part': 'id', 'mine': 'true'}).get('items', [])
        # Uploads use the channel selected by OAuth, not an arbitrary owned channel.
        if len(target) != 1 or len(own) != 1 or target[0]['id'] != own[0]['id']:
            raise UploadError('Verkeerd kanaal gekoppeld. Kies ' + CHANNEL + ' bij Google.')
        return target[0]['id']

    def playlist(self, channel_id):
        found, page = [], None
        while True:
            query = {'part': 'snippet,status', 'mine': 'true', 'maxResults': 50}
            if page:
                query['pageToken'] = page
            result = self.api('playlists', query)
            found.extend(item for item in result.get('items', [])
                         if item['snippet']['title'] == PLAYLIST and item['snippet']['channelId'] == channel_id)
            page = result.get('nextPageToken')
            if not page:
                break
        if len(found) > 1:
            raise UploadError('Er zijn meerdere afspeellijsten Koningstraat. Geef ze unieke namen.')
        if found:
            if found[0]['status']['privacyStatus'] == 'public':
                raise UploadError('Zet de afspeellijst Koningstraat eerst op verborgen of privé.')
            return found[0]['id']
        # Re-list after an uncertain POST on the next attempt; never cache a failed creation.
        return self.api('playlists', {'part': 'snippet,status'}, {
            'snippet': {'title': PLAYLIST, 'description': 'Speedcamera · passages vanaf 40 km/u'},
            'status': {'privacyStatus': 'unlisted'},
        })['id']

    def add_to_playlist(self, playlist, video):
        existing = self.api('playlistItems', {'part': 'id', 'playlistId': playlist, 'videoId': video})
        if not existing.get('items'):
            self.api('playlistItems', {'part': 'snippet'}, {'snippet': {
                'playlistId': playlist, 'resourceId': {'kind': 'youtube#video', 'videoId': video}}})

    def thumbnail(self, video, photo):
        # Processing must finish before assigning the thumbnail, including Shorts.
        result = self.api('videos', {'part': 'processingDetails,status', 'id': video})
        items = result.get('items', [])
        if not items or items[0].get('processingDetails', {}).get('processingStatus') != 'succeeded':
            raise UploadError('YouTube verwerkt de video nog; de snelheidsfoto volgt automatisch.')
        if items[0].get('status', {}).get('privacyStatus') not in ('unlisted', 'private'):
            raise UploadError('De YouTube-video staat niet meer op verborgen of privé.')
        # Use the exact annotated gallery JPEG, not a frame or resized substitute.
        # Reject exceptional oversized images rather than silently changing the preview.
        if Path(photo).stat().st_size > THUMBNAIL_MAX_BYTES:
            raise UploadError('Snelheidsfoto is te groot voor de YouTube-preview.')
        with Path(photo).open('rb') as file:
            data = file.read(THUMBNAIL_MAX_BYTES + 1)
        if len(data) > THUMBNAIL_MAX_BYTES:
            raise UploadError('Snelheidsfoto is te groot voor de YouTube-preview.')
        self.request(UPLOAD + 'thumbnails/set?' + urlencode({'videoId': video}), 'POST', data,
                     {**self.auth(), 'Content-Type': 'image/jpeg'})

    def begin(self, job, size):
        stamp = datetime.strptime(job['name'][:21], '%Y%m%dT%H%M%S%f').replace(tzinfo=timezone.utc)
        local = stamp.astimezone(ZoneInfo('Europe/Amsterdam')).strftime('%d-%m-%Y %H:%M:%S')
        direction = {'A-B': 'Afferden uit', 'B-A': 'Afferden in'}.get(job['direction'], 'Onbekend')
        body = {'snippet': {'title': f"Koningstraat · {job['speed']:g} km/u · {local} · {direction}",
                            'description': f"Verkeersobservatie. Gemeten snelheid: {job['speed']:g} km/u.\n"
                                           f"{local} (Europe/Amsterdam) · {direction}.\n"
                                           'Indicatieve videometing, geen officiële snelheidscontrole.',
                            'categoryId': '2'},
                'status': {'privacyStatus': 'unlisted', 'selfDeclaredMadeForKids': False}}
        _, headers, _ = self.request(UPLOAD + 'videos?' + urlencode({
            'uploadType': 'resumable', 'part': 'snippet,status', 'notifySubscribers': 'false'}),
            'POST', json.dumps(body).encode(), {**self.auth(), 'Content-Type': 'application/json',
            'X-Upload-Content-Length': str(size), 'X-Upload-Content-Type': 'video/mp4'}, raw=True)
        uri = headers.get('Location', '')
        parsed = urlsplit(uri)
        if parsed.scheme != 'https' or parsed.netloc != 'www.googleapis.com' or not parsed.path.startswith('/upload/youtube/'):
            raise UploadError('YouTube gaf geen geldig uploadadres terug.')
        return uri

    def resume(self, session, clip, active):
        size = clip.stat().st_size
        # Query remote progress on EVERY resume, including after a lost final response.
        code, headers, body = self.request(session, 'PUT', b'', {
            **self.auth(), 'Content-Range': f'bytes */{size}', 'Content-Length': '0'}, raw=True)
        with clip.open('rb') as file:
            while code == 308:
                if not active():
                    raise UploadError('Uploads gepauzeerd.')
                received = headers.get('Range', '')
                if received and not re.fullmatch(r'bytes=0-\d+', received):
                    raise UploadError('Onverwachte uploadvoortgang van YouTube.')
                offset = int(received.split('-')[1]) + 1 if received else 0
                if offset >= size:
                    raise UploadError('YouTube heeft de upload nog niet bevestigd.')
                file.seek(offset)
                chunk = file.read(1024 * 1024)
                code, headers, body = self.request(session, 'PUT', chunk, {
                    **self.auth(), 'Content-Type': 'video/mp4',
                    'Content-Range': f'bytes {offset}-{offset + len(chunk) - 1}/{size}'}, raw=True)
        result = json.loads(body)
        if not re.fullmatch(r'[A-Za-z0-9_-]{11}', result.get('id', '')):
            raise UploadError('Geen bevestigde YouTube-video ontvangen.')
        return result['id']


def make_photo_clip(photo, output):
    import av
    from PIL import Image
    with Image.open(photo) as image:
        image = image.convert('RGB')
        even_size = (max(2, image.width // 2 * 2), max(2, image.height // 2 * 2))
        if image.size != even_size:
            image = image.resize(even_size)
    with av.open(str(output), 'w', format='mp4') as target:
        encoded = target.add_stream('libx264', rate=10)
        encoded.width, encoded.height = image.size
        encoded.pix_fmt = 'yuv420p'
        encoded.codec_context.thread_count = 1
        encoded.options = VIDEO_QUALITY.copy()
        for index in range(50):
            frame = av.VideoFrame.from_image(image)
            frame.pts = index
            frame.time_base = Fraction(1, 10)
            for packet in encoded.encode(frame):
                target.mux(packet)
        for packet in encoded.encode():
            target.mux(packet)


def make_clip(job, output, source_root):
    """Seek and encode a short video at original resolution and frame rate."""
    import av
    path = Path(job['path']).resolve()
    if not path.is_relative_to(Path(source_root).resolve()):
        raise UploadError('Bronvideo staat buiten de ingestelde videomap.')
    fingerprint = (job['size'], job['mtime_ns'])
    stat = path.stat()
    if (stat.st_size, stat.st_mtime_ns) != fingerprint:
        raise UploadError('Bronvideo is gewijzigd; dit fragment wordt niet geüpload.')
    seconds = job['offset_us'] / 1_000_000
    duration = float(json.loads(job['config'])['meters']) * 3.6 / float(job['speed'])
    begin, end = max(0, seconds - duration - 3), seconds + 3
    if not math.isfinite(duration) or not 0 < duration < 60:
        raise UploadError('Ongeldige passageduur.')
    count = 0
    with path.open('rb') as file, av.open(file, options={'protocol_whitelist': 'file,pipe'}) as source:
        stream = source.streams.video[0]
        stream.thread_count = 1
        first = next(source.decode(stream))
        origin = float(first.pts * first.time_base)
        source.seek(int((origin + begin) / stream.time_base), stream=stream, backward=True)
        with av.open(str(output), 'w', format='mp4') as target:
            rate = stream.average_rate or Fraction(25)
            encoded = target.add_stream('libx264', rate=rate)
            # H.264/yuv420p requires even dimensions; normal camera resolutions are already even.
            encoded.width = max(2, stream.codec_context.width // 2 * 2)
            encoded.height = max(2, stream.codec_context.height // 2 * 2)
            encoded.pix_fmt = 'yuv420p'
            encoded.codec_context.thread_count = 1
            encoded.codec_context.time_base = Fraction(1, 90000)
            encoded.options = VIDEO_QUALITY.copy()
            first_stamp = None
            for frame in source.decode(stream):
                stamp = float(frame.pts * frame.time_base)
                if stamp - origin < begin:
                    continue
                if stamp - origin > end:
                    break
                first_stamp = stamp if first_stamp is None else first_stamp
                frame = frame.reformat(width=encoded.width, height=encoded.height, format='yuv420p')
                frame.pts = round((stamp - first_stamp) * 90000)
                frame.time_base = Fraction(1, 90000)
                for packet in encoded.encode(frame):
                    target.mux(packet)
                count += 1
            for packet in encoded.encode():
                target.mux(packet)
    if not count:
        raise UploadError('Geen beelden gevonden rond de passage.')
    stat = path.stat()
    if (stat.st_size, stat.st_mtime_ns) != fingerprint:
        output.unlink(missing_ok=True)
        raise UploadError('Bronvideo is tijdens het knippen gewijzigd.')


class Worker:
    def __init__(self, data, source_root, database=None):
        self.data = Path(data)
        self.root = self.data / 'youtube'
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.source_root = Path(source_root)
        self.database = Path(database) if database else self.data / 'foto-index.sqlite'
        self.api = YouTube(self.root / 'token.json')
        self.db = sqlite3.connect(self.root / 'queue.sqlite', timeout=2, uri=True)
        os.chmod(self.root / 'queue.sqlite', 0o600)
        self.db.row_factory = sqlite3.Row
        self.db.execute('''CREATE TABLE IF NOT EXISTS job (
            name TEXT PRIMARY KEY, payload TEXT NOT NULL, session TEXT, video TEXT,
            playlist TEXT, thumbnail INTEGER NOT NULL DEFAULT 0, done INTEGER NOT NULL DEFAULT 0,
            attempts INTEGER NOT NULL DEFAULT 0, next_try REAL NOT NULL DEFAULT 0, error TEXT)''')
        self.db.commit()

    def settings(self):
        return read_json(self.root / 'settings.json', {})

    def active(self):
        return self.settings().get('enabled') is True

    def collect(self, since):
        if not self.database.is_file():
            return
        # ATTACH is read-only. No schema changes or writes reach the scanner DB.
        self.db.execute('ATTACH DATABASE ? AS measurements', (self.database.resolve().as_uri() + '?mode=ro',))
        try:
            rows = self.db.execute('''SELECT m.name, m.speed, m.direction, v.offset_us, s.config,
                        f.path, f.size, f.mtime_ns
                FROM measurements.video_passage v
                JOIN measurements.measurement m ON m.name=v.name
                JOIN measurements.video_source s ON s.source=v.source
                JOIN measurements.video_file f ON f.source=v.source AND f.channel=m.channel
                WHERE m.name>=? AND m.speed>=? AND m.photo_status LIKE 'saved%'
                  AND NOT EXISTS (SELECT 1 FROM job j WHERE j.name=m.name)
                GROUP BY m.name ORDER BY m.name LIMIT 100''', (since, AUTO_UPLOAD_MIN_SPEED)).fetchall()
            with self.db:
                for row in rows:
                    if PHOTO_NAME.fullmatch(row['name']):
                        self.db.execute('INSERT OR IGNORE INTO job(name,payload) VALUES (?,?)',
                                        (row['name'], json.dumps(dict(row))))
        finally:
            self.db.execute('DETACH DATABASE measurements')

    def collect_manual(self):
        requests = self.root / 'requests'
        if not requests.is_dir() or not self.database.is_file():
            return
        names = [p.name for p in requests.iterdir() if PHOTO_NAME.fullmatch(p.name) and p.is_file()]
        if not names:
            return
        with closing(sqlite3.connect(self.database.resolve().as_uri() + '?mode=ro', uri=True)) as db:
            db.row_factory = sqlite3.Row
            for name in names:
                row = db.execute("""SELECT m.name, m.speed, m.direction, v.offset_us, s.config,
                            f.path, f.size, f.mtime_ns
                    FROM video_passage v JOIN measurement m ON m.name=v.name
                    JOIN video_source s ON s.source=v.source
                    JOIN video_file f ON f.source=v.source AND f.channel=m.channel
                    WHERE m.name=? AND m.photo_status LIKE 'saved%' ORDER BY f.path LIMIT 1""", (name,)).fetchone()
                if row:
                    payload = dict(row)
                    if not Path(payload["path"]).is_file():
                        payload.pop("path")
                else:
                    photo = db.execute("""SELECT p.name, coalesce(m.speed,p.speed) AS speed, m.direction
                        FROM photo p LEFT JOIN measurement m ON m.name=p.name WHERE p.name=?""", (name,)).fetchone()
                    if not photo or photo['speed'] is None:
                        continue
                    payload = dict(photo)
                with self.db:
                    self.db.execute('INSERT OR IGNORE INTO job(name,payload) VALUES (?,?)',
                                    (name, json.dumps(payload)))
                    done = self.db.execute('SELECT done FROM job WHERE name=?', (name,)).fetchone()[0]
                if done:
                    (requests / name).unlink(missing_ok=True)

    def update(self, name, **values):
        allowed = {'session', 'video', 'playlist', 'thumbnail', 'done', 'attempts', 'next_try', 'error'}
        if not values.keys() <= allowed:
            raise ValueError('Invalid queue update')
        with self.db:
            self.db.execute('UPDATE job SET ' + ','.join(key + '=?' for key in values) + ' WHERE name=?',
                            (*values.values(), name))

    def process(self, row, manual=False):
        active = lambda: self.active() or manual
        job = json.loads(row['payload'])
        name = row['name']
        clip = self.root / (hashlib.sha256(name.encode()).hexdigest() + '.mp4')
        photo = self.data / 'fotos' / name
        if not PHOTO_NAME.fullmatch(name) or not photo.is_file():
            raise UploadError('De snelheidsfoto ontbreekt; upload uitgesteld.')
        # Verify the selected account before EVERY job, also when finishing a previous upload.
        channel = self.api.verify_channel()
        playlist = self.api.playlist(channel)
        video = row['video']
        if not active():
            return
        if not video:
            session = row['session']
            if not session:
                clip.unlink(missing_ok=True)
                if job.get("path"):
                    make_clip(job, clip, self.source_root)
                else:
                    make_photo_clip(photo, clip)
                if not active():
                    clip.unlink(missing_ok=True)
                    return
                session = self.api.begin(job, clip.stat().st_size)
                self.update(name, session=session)
            elif not clip.is_file():
                # Never regenerate different bytes for an existing resumable session.
                raise UploadError('Uploadfragment ontbreekt; controle nodig om dubbele uploads te voorkomen.')
            video = self.api.resume(session, clip, active)
            # Commit the ID BEFORE playlist/thumbnail calls. Failures never upload it again.
            self.update(name, video=video, session=None)
            clip.unlink(missing_ok=True)
        if not active():
            return
        if row['playlist'] != playlist:
            self.api.add_to_playlist(playlist, video)
            self.update(name, playlist=playlist)
        if not active():
            return
        if not row['thumbnail']:
            self.api.thumbnail(video, photo)
            self.update(name, thumbnail=1)
        self.update(name, done=1, error=None)

    def status(self, state, message):
        pending, done = self.db.execute('SELECT sum(done=0),sum(done=1) FROM job').fetchone()
        recent = [dict(row) for row in self.db.execute('''SELECT video,done,error FROM job
                      WHERE video IS NOT NULL ORDER BY rowid DESC LIMIT 10''')]
        private_json(self.root / 'status.json', {'state': state, 'message': message,
            'updated': time.time(), 'pending': pending or 0, 'done': done or 0, 'recent': recent})

    def tick(self):
        config = self.settings()
        self.collect_manual()
        if not (self.root / 'token.json').is_file():
            self.status('not-linked', 'Koppel eerst ' + CHANNEL + '.')
            return
        enabled = config.get('enabled') is True
        if enabled:
            since = config.get('since', '')
            if not re.fullmatch(r'\d{8}T\d{12}Z', since):
                raise UploadError('Geen geldige starttijd ingesteld. Activeer uploads via Beheer.')
            self.collect(since)
        rows = self.db.execute('SELECT * FROM job WHERE done=0 AND next_try<=? ORDER BY next_try,rowid',
                               (time.time(),)).fetchall()
        row = next((r for r in rows if PHOTO_NAME.fullmatch(r['name']) and
                    (self.root / 'requests' / r['name']).is_file()), None)
        manual = row is not None
        if row is None and enabled:
            # Apply the current limit to jobs queued under the previous policy too.
            row = next((r for r in rows if
                        json.loads(r['payload']).get('speed', 0) >= AUTO_UPLOAD_MIN_SPEED), None)
        if row is None:
            self.status('waiting' if enabled else 'paused',
                        'Gereed; wacht op passages.' if enabled else 'Automatische uploads staan uit.')
            return
        try:
            self.status('uploading', 'Fragment, afspeellijst en snelheidsfoto worden verwerkt.')
            self.process(row, manual=manual)
            if manual and self.db.execute('SELECT done FROM job WHERE name=?', (row['name'],)).fetchone()[0]:
                (self.root / 'requests' / row['name']).unlink(missing_ok=True)
            self.status('waiting', 'Uploadtaak bijgewerkt.')
        except Exception as error:
            message = str(error) if isinstance(error, UploadError) else 'Upload tijdelijk mislukt (' + type(error).__name__ + ').'
            attempts = row['attempts'] + 1
            delay = min(3600, 30 * 2 ** min(attempts, 7))
            if 'HTTP 403' in message or 'HTTP 429' in message:
                delay = 3600
            self.update(row['name'], attempts=attempts, next_try=time.time() + delay, error=message)
            self.status('retry', message)


def main():
    import fcntl
    data = Path(os.environ.get('DATA_DIR', '/data'))
    root = data / 'youtube'
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (root / 'worker.lock').open('w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        try:
            os.nice(10)
        except OSError:
            pass
        worker = Worker(data, os.environ.get('VIDEO_FOLDER', '/video-source'))
        while True:
            try:
                worker.tick()
            except Exception as error:
                message = str(error) if isinstance(error, UploadError) else 'Uploadtaak wacht (' + type(error).__name__ + ').'
                worker.status('error', message)
            time.sleep(15)


if __name__ == '__main__':
    main()

