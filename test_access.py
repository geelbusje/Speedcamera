import unittest, nas, time, os
from unittest.mock import patch, Mock

class Access(unittest.TestCase):
    def setUp(self):
        self.page = object.__new__(nas.Page)
        self.page.client_address = ("192.168.68.25", 30000)
        self.page.headers = {"Host":"hano-nas:8765","Origin":"http://hano-nas:8765"}
        self.page.send_error = Mock()
        self.page.reply = Mock()
        self.page.json_body = lambda: {}
        env = patch.dict(os.environ, ACCESS_HASH="a"*64)
        env.start()
        self.addCleanup(env.stop)

    def test_anonymous_read(self):
        import sqlite3
        db = sqlite3.connect(':memory:')
        db.row_factory = sqlite3.Row
        db.executescript('CREATE TABLE photo(name, speed, channel, direction, dark, color, vehicle, size); CREATE TABLE measurement(name, speed, channel, direction, dark, photo_status);')
        self.addCleanup(db.close)
        with patch.object(nas, 'archive', db, create=True):
            for path in ('/sessie', '/fotos', '/metingen', '/ranglijst', '/foto-overzicht', '/foto-statistieken'):
                self.page.path = path
                self.page.do_GET()
                self.page.send_error.assert_not_called()
                self.page.reply.assert_called_once()
                self.page.reply.reset_mock()

    def test_anonymous_cannot_manage(self):
        for path in ('/video-import', '/video-stop', '/video-calibration', '/foto-bewerken', '/foto-verwijderen', '/meting-verwijderen', '/login', '/kanaal', '/bewaar', '/meting', '/gebruikers', '/gebruikers/login'):
            self.page.path = path
            self.page.do_POST()
            self.page.send_error.assert_called_once_with(403)
            self.page.send_error.reset_mock()
        for path in ('/video-status', '/video-calibration'):
            self.page.path = path
            self.page.do_GET()
            self.page.send_error.assert_called_once_with(403)
            self.page.send_error.reset_mock()

    def test_calibration_persists_per_channel(self):
        import tempfile, json
        from pathlib import Path
        with tempfile.TemporaryDirectory() as directory, patch.object(nas, 'ROOT', Path(directory)), patch.object(self.page, 'authorized', return_value=True):
            for channel in (1, 2):
                self.page.json_body = lambda: dict(channel=channel, points=[[100,320],[350,320]], meters=channel*10)
                self.page.path = '/video-calibration'
                self.page.do_POST()
            self.page.reply.reset_mock()
            self.page.do_GET()
            result = json.loads(self.page.reply.call_args.args[0])
            self.assertEqual(result['1']['meters'], 10)
            self.assertEqual(result['2']['meters'], 20)
            self.page.send_error.assert_not_called()

    def test_logout(self):
        with patch.dict(nas.sessions, {"test":time.monotonic()+60}):
            self.page.headers["X-Key"] = "test"
            self.assertTrue(self.page.authorized())
            self.page.path = "/uitloggen"
            self.page.do_POST()
            self.assertFalse(self.page.authorized())
