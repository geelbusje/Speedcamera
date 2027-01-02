"""Access checks using a temporary website and a local, read-only measurement service."""
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from unittest import TestCase, mock
import importlib.util
import json
import os
import secrets
import sqlite3
import tempfile
import shutil
import threading
import time


spec = importlib.util.spec_from_file_location('admin_server', Path(__file__).with_name('server.py'))
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)


class TestAdmin(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.data = Path(cls.folder.name)
        cls.root = cls.data / 'clean-site'
        cls.root.mkdir()
        cls.record = cls.data / '.speedcamera-admin.json'
        cls.db = cls.data / 'measurements.sqlite'
        cls.name = '20261229T100000000000Z-00000001.jpg'
        (cls.data / 'fotos').mkdir()
        (cls.data / 'fotos' / cls.name).write_bytes(b'gallery image')
        (cls.root / 'sample.jpg').write_bytes(b'calibration image')
        (cls.root / 'version.json').write_text(json.dumps({'commit': 'test-version'}))
        for name in ('index.html', 'app.js'):
            (cls.root / name).write_bytes(Path(__file__).with_name(name).read_bytes())
        with closing(sqlite3.connect(cls.db)) as db:
            db.executescript('''PRAGMA journal_mode=WAL;
                CREATE TABLE photo(name TEXT PRIMARY KEY, speed INTEGER, vehicle TEXT, color TEXT);
                CREATE TABLE measurement(name TEXT PRIMARY KEY, speed INTEGER, direction TEXT);''')
            db.execute("INSERT INTO photo VALUES (?, 42, 'Motorfiets', 'Zwart')", (cls.name,))
            db.execute("INSERT INTO measurement VALUES (?, 42, 'A-B')", (cls.name,))
            db.commit()
        for patch in (mock.patch.multiple(server, ROOT=cls.root, DATA=cls.data, ADMIN_FILE=cls.record),
                      mock.patch.dict(os.environ, MEASUREMENT_DB=str(cls.db)),
                      mock.patch.object(server.Handler, 'log_message', lambda *args: None)):
            patch.start()
            cls.addClassCleanup(patch.stop)
        cls.http = server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        cls.host = '127.0.0.1:%s' % cls.http.server_port
        cls.addClassCleanup(cls.http.server_close)
        threading.Thread(target=cls.http.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.http.shutdown)

    def setUp(self):
        server.SESSIONS.clear()
        server.FAILURES.clear()
        self.record.unlink(missing_ok=True)
        self.password = secrets.token_urlsafe(24)
        shutil.rmtree(self.data / 'youtube', ignore_errors=True)

    def request(self, path, method='GET', payload=None, cookie=None, origin=None):
        headers = {}
        if method == 'POST':
            headers['Origin'] = origin if origin is not None else 'http://' + self.host
            headers['Content-Type'] = 'application/json'
        if cookie:
            headers['Cookie'] = cookie
        body = json.dumps(payload) if payload is not None else None
        with closing(HTTPConnection(self.host, timeout=5)) as client:
            client.request(method, path, body, headers)
            response = client.getresponse()
            return response.status, response.headers, response.read()

    def login(self):
        server.set_password(self.password)
        code, headers, _ = self.request('/admin/login', 'POST', {'password': self.password})
        self.assertEqual(code, 200)
        cookie = headers['Set-Cookie']
        self.assertIn('Path=/admin/', cookie)
        self.assertIn('HttpOnly', cookie)
        self.assertIn('SameSite=Strict', cookie)
        return cookie.split(';')[0]

    def test_public_video_queue_contains_only_cached_aggregate(self):
        with mock.patch.object(server, 'video_queue', {'pending': 17, 'updated': time.time()}), \
             mock.patch.object(server, 'count_pending_videos', side_effect=AssertionError('HTTP must not scan')):
            code, headers, body = self.request('/video-queue')
            self.assertEqual(code, 200)
            self.assertEqual(headers['Cache-Control'], 'no-store')
            self.assertEqual(json.loads(body)['pending'], 17)
            self.assertEqual(set(json.loads(body)), {'pending', 'updated'})
        code, _, body = self.request('/')
        self.assertEqual(code, 200)
        self.assertIn(b'id="video-queue-count"', body)

    def test_vehicle_labels_require_admin_and_train_only_when_requested(self):
        payload = {'name': self.name, 'vehicle': 'Tractor', 'color': 'Groen', 'learn': True}
        self.assertEqual(self.request('/admin/photo-labels', 'POST', payload)[0], 401)
        cookie = self.login()
        self.assertEqual(self.request('/admin/photo-labels', 'POST', payload, cookie, 'https://other.invalid')[0], 403)
        with closing(sqlite3.connect(self.db)) as db, db:
            previous = db.execute('SELECT vehicle,color FROM photo WHERE name=?', (self.name,)).fetchone()
            db.execute('CREATE TABLE IF NOT EXISTS recognition(name TEXT PRIMARY KEY, features TEXT, color TEXT, vehicle TEXT)')
            db.execute('DELETE FROM recognition WHERE name=?', (self.name,))
        try:
            self.assertEqual(self.request('/admin/photo-labels', 'POST', payload, cookie)[0], 400)
            with closing(sqlite3.connect(self.db)) as db:
                self.assertEqual(db.execute('SELECT vehicle,color FROM photo WHERE name=?', (self.name,)).fetchone(), previous)
            self.assertEqual(self.request('/admin/photo-labels', 'POST', dict(payload, vehicle='Invalid'), cookie)[0], 400)
            with closing(sqlite3.connect(self.db)) as db, db:
                db.execute('INSERT INTO recognition VALUES (?, ?, NULL, NULL)', (self.name, '[[1],[0.2]]'))
            self.assertEqual(self.request('/admin/photo-labels', 'POST', dict(payload, learn=False), cookie)[0], 200)
            with closing(sqlite3.connect(self.db)) as db:
                self.assertEqual(db.execute('SELECT vehicle,color FROM recognition WHERE name=?', (self.name,)).fetchone(), (None, None))
            code, _, body = self.request('/admin/photo-labels', 'POST', payload, cookie)
            self.assertEqual(code, 200)
            self.assertTrue(json.loads(body)['learned'])
            with closing(sqlite3.connect(self.db)) as db:
                self.assertEqual(db.execute('SELECT vehicle,color FROM photo WHERE name=?', (self.name,)).fetchone(), ('Tractor', 'Groen'))
                self.assertEqual(db.execute('SELECT vehicle,color FROM recognition WHERE name=?', (self.name,)).fetchone(), ('Tractor', 'Groen'))
            self.assertEqual(self.request('/admin/photo-labels', 'POST', dict(payload, name='20261229T100000000000Z-99999999.jpg'), cookie)[0], 404)
        finally:
            with closing(sqlite3.connect(self.db)) as db, db:
                db.execute('UPDATE photo SET vehicle=?,color=? WHERE name=?', (*previous, self.name))
                db.execute('DELETE FROM recognition WHERE name=?', (self.name,))

    def test_console_setup_is_local_and_repeatable(self):
        with mock.patch.object(server.sys.stdin, 'isatty', return_value=True), \
                mock.patch.object(server.getpass, 'getpass', side_effect=[self.password, self.password]), \
                mock.patch('builtins.print'):
            server.configure_admin()
        self.assertEqual(self.request('/admin/login', 'POST', {'password': self.password})[0], 200)
        saved = self.record.read_bytes()
        with mock.patch.object(server.sys.stdin, 'isatty', return_value=True), \
                mock.patch.object(server.getpass, 'getpass', side_effect=[self.password, secrets.token_urlsafe(24)]):
            with self.assertRaises(SystemExit):
                server.configure_admin()
        self.assertEqual(saved, self.record.read_bytes())
        with self.assertRaises(ValueError):
            server.set_password(secrets.token_hex(4))
        self.assertEqual(saved, self.record.read_bytes())

    def test_public_gallery_statistics_and_limits(self):
        for path in ('/', '/index.html', '/app.js?v=access1', '/statistics', '/speed-timeline',
                     '/gallery?weekday=dinsdag', '/vehicle-photo/' + self.name, '/summary'):
            with self.subTest(path=path):
                self.assertEqual(self.request(path)[0], 200)
        page = self.request('/')[2]
        for marker in (b'id="gallery-grid"', b'id="analysis"', b'id="login-form"'):
            self.assertIn(marker, page)
        for marker in (b'id="logout"', b'id="setup"', b'id="system"', b'id="measurements"', b'id="youtube"'):
            self.assertNotIn(marker, page)
        self.assertEqual(json.loads(self.request('/summary')[2]), {'summary': {'count': 1, 'average': 42}})
        self.assertEqual(self.request('/admin/')[1]['Location'], '/#beheer')
        self.assertEqual(self.request('/admin/login', 'POST', {'password': self.password})[0], 503)

    def test_public_minute_passages(self):
        status, _, body = self.request('/minute-passages?hour=11&from=2026-12-29&to=2026-12-29')
        self.assertEqual(status, 200)
        minutes = json.loads(body)['minutes']
        self.assertEqual(len(minutes), 60)
        self.assertEqual(minutes[0], ['11:00', [1, 0, 0]])
        self.assertEqual(minutes[1], ['11:01', [0, 0, 0]])
        self.assertEqual(self.request('/minute-passages?hour=24')[0], 400)
        with mock.patch.dict(os.environ, MEASUREMENT_DB=str(self.data / 'missing.sqlite')):
            status, _, body = self.request('/minute-passages?hour=11')
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body)['minutes'][0], ['11:00', [0, 0, 0]])

    def test_photo_attributes_absent_from_public_and_admin_gallery(self):
        cookie = self.login()
        for path, session in (('/', None), ('/admin/', cookie)):
            code, _, page = self.request(path, cookie=session)
            self.assertEqual(code, 200)
            for marker in (b'name="vehicle"', b'name="color"', b'id="photo-labels"',
                           b'id="photo-label-form"', b'id="label-vehicle"', b'id="label-color"'):
                self.assertNotIn(marker, page)
            for marker in (b'name="direction"', b'name="weekday"', b'id="photo-youtube"'):
                self.assertIn(marker, page)
        self.assertIn(b'id="photo-upload"', self.request('/admin/', cookie=cookie)[2])

    def test_private_resources_require_session_and_no_static_fallback(self):
        server.set_password(self.password)
        for path in ('/admin/measurements', '/admin/version', '/admin/calibration', '/admin/sample.jpg', '/admin/youtube'):
            self.assertEqual(self.request(path)[0], 401)
        for path in ('/admin/github-update', '/admin/calibration', '/github-update', '/calibration', '/admin/youtube', '/admin/youtube-token'):
            self.assertEqual(self.request(path, 'POST', {})[0], 401)
        for path in ('/sample.jpg', '/version.json', '/server.py', '/measurements', '/version',
                     '/calibration', '/.speedcamera-admin.json', '/index.html.update'):
            self.assertEqual(self.request(path)[0], 404)
        self.assertEqual(self.request('/admin/sample.jpg', 'HEAD')[0], 501)

    def test_youtube_setup_is_private_explicit_and_credentials_never_returned(self):
        cookie = self.login()
        initial = json.loads(self.request('/admin/youtube', cookie=cookie)[2])
        self.assertFalse(initial['enabled'])
        self.assertFalse(initial['linked'])
        self.assertEqual(self.request('/admin/youtube', 'POST', {'enabled': True}, cookie)[0], 400)
        token = {'client_id': 'placeholder.apps.googleusercontent.com', 'client_secret': 'test-client-value',
                 'refresh_token': 'test-refresh-value', 'scopes': ['https://www.googleapis.com/auth/youtube.force-ssl',
                                                                 'https://www.googleapis.com/auth/youtube.readonly'],
                 'token_uri': 'https://untrusted.invalid/token'}
        code, _, body = self.request('/admin/youtube-token', 'POST', token, cookie)
        self.assertEqual(code, 200)
        self.assertNotIn(token['client_secret'].encode(), body)
        self.assertNotIn(token['refresh_token'].encode(), body)
        token_file = self.data / 'youtube' / 'token.json'
        self.assertEqual(token_file.stat().st_mode & 0o777, 0o600)
        self.assertNotIn('token_uri', json.loads(token_file.read_text()))
        self.assertEqual(self.request('/admin/youtube', 'POST', {'enabled': True}, cookie, 'https://elsewhere.invalid')[0], 403)
        self.assertEqual(self.request('/admin/youtube', 'POST', {'enabled': True}, cookie)[0], 200)
        first = json.loads((self.data / 'youtube' / 'settings.json').read_text())
        self.assertTrue(first['enabled'])
        self.assertEqual(self.request('/admin/youtube', 'POST', {'enabled': False}, cookie)[0], 200)
        self.assertEqual(self.request('/admin/youtube', 'POST', {'enabled': True}, cookie)[0], 200)
        self.assertEqual(json.loads((self.data / 'youtube' / 'settings.json').read_text())['since'], first['since'])
        for path in ('/youtube/token.json', '/admin/youtube/token.json', '/youtube/status.json'):
            self.assertEqual(self.request(path, cookie=cookie)[0], 404)

    def test_authenticated_content_logout_and_post_origin(self):
        cookie = self.login()
        self.assertEqual(self.record.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(self.password, self.record.read_text())
        page = self.request('/admin/', cookie=cookie)
        self.assertIn(b'id="logout"', page[2])
        self.assertIn(b'id="setup"', page[2])
        self.assertIn(b'id="system"', page[2])
        self.assertIn(b'id="measurements"', page[2])
        self.assertEqual(page[1]['Cache-Control'], 'no-store')
        for path in ('/admin/measurements', '/admin/version', '/admin/calibration', '/admin/sample.jpg'):
            self.assertEqual(self.request(path, cookie=cookie)[0], 200)
        self.assertEqual(self.request('/admin/logout', 'POST', cookie=cookie, origin='https://other.invalid')[0], 403)
        self.assertEqual(self.request('/admin/calibration', 'POST', {}, cookie)[0], 400)
        with mock.patch.object(server, 'urlopen', side_effect=OSError('offline')) as fetch:
            self.assertEqual(self.request('/admin/github-update', 'POST', cookie=cookie)[0], 502)
            fetch.assert_called_once()
        code, headers, _ = self.request('/admin/logout', 'POST', cookie=cookie)
        self.assertEqual(code, 200)
        self.assertIn('Max-Age=0', headers['Set-Cookie'])
        self.assertEqual(self.request('/admin/version', cookie=cookie)[0], 401)

    def test_password_change_expiry_and_missing_credentials(self):
        cookie = self.login()
        server.set_password(secrets.token_urlsafe(24))
        self.assertEqual(self.request('/admin/measurements', cookie=cookie)[0], 401)
        cookie = self.login()
        with mock.patch.object(server.time, 'monotonic', return_value=time.monotonic() + server.SESSION_TTL + 1):
            self.assertEqual(self.request('/admin/version', cookie=cookie)[0], 401)
        cookie = self.login()
        self.record.unlink()
        self.assertEqual(self.request('/admin/calibration', cookie=cookie)[0], 401)

    def test_login_throttle_and_secure_cookie(self):
        server.set_password(self.password)
        data = {'password': self.password}
        self.assertEqual(self.request('/admin/login', 'POST', data, origin='')[0], 403)
        response = self.request('/admin/login', 'POST', data, origin='https://' + self.host)
        self.assertIn('; Secure', response[1]['Set-Cookie'])
        wrong = {'password': secrets.token_urlsafe(20)}
        for _ in range(5):
            self.assertEqual(self.request('/admin/login', 'POST', wrong)[0], 401)
        self.assertEqual(self.request('/admin/login', 'POST', wrong)[0], 429)
        self.assertEqual(self.request('/statistics')[0], 200)

    def test_local_setup_and_reads_do_not_block_recording(self):
        with closing(sqlite3.connect(self.db, timeout=1)) as writer:
            writer.execute('BEGIN IMMEDIATE')
            try:
                writer.execute("INSERT INTO measurement VALUES ('20261229T110000', 27, 'B-A')")
                cookie = self.login()
                for path in ('/gallery', '/summary', '/statistics', '/admin/measurements'):
                    self.assertEqual(self.request(path, cookie=cookie)[0], 200)
                writer.execute("INSERT INTO measurement VALUES ('20261229T110001', 31, 'B-A')")
                self.assertEqual(writer.execute('SELECT count(*) FROM measurement').fetchone()[0], 3)
            finally:
                writer.rollback()


