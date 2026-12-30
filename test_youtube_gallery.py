import importlib.util
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch
import youtube_upload as yt

spec = importlib.util.spec_from_file_location('gallery_server', Path(__file__).parent / 'clean-site' / 'server.py')
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)
NAME = '20261229T120000000000Z-12345678.jpg'


class GalleryYoutubeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.worker = yt.Worker(self.root, self.root / 'videos')
        self.addCleanup(self.worker.db.close)
        (self.root / 'fotos').mkdir()
        (self.root / 'fotos' / NAME).write_bytes(b'photo')
        with closing(sqlite3.connect(self.worker.database)) as db:
            db.executescript('''CREATE TABLE photo(name,speed);
                CREATE TABLE measurement(name,speed,direction,channel,photo_status);
                CREATE TABLE video_passage(name,source,offset_us);
                CREATE TABLE video_source(source,config);
                CREATE TABLE video_file(source,channel,path,size,mtime_ns);''')
            db.execute('INSERT INTO photo VALUES (?, ?)', (NAME, 30))
            db.execute('INSERT INTO measurement VALUES (?, ?, ?, 1, ?)', (NAME, 30, 'A-B', 'saved'))
            db.commit()
        yt.private_json(self.worker.root / 'token.json', {'test': True})
        yt.private_json(self.worker.root / 'settings.json', {'enabled': False})

    def test_manual_photo_upload_without_enabling_automatic_uploads(self):
        api = Mock()
        api.verify_channel.return_value = 'channel'
        api.playlist.return_value = 'playlist'
        api.begin.return_value = 'session'
        api.resume.return_value = 'abcdefghijk'
        self.worker.api = api
        self.worker.tick()
        api.verify_channel.assert_not_called()
        requests = self.worker.root / 'requests'
        requests.mkdir()
        (requests / NAME).touch()
        with patch.object(yt, 'make_photo_clip', side_effect=lambda photo, output: output.write_bytes(b'clip')):
            self.worker.tick()
        self.assertFalse((requests / NAME).exists())
        self.assertEqual(self.worker.db.execute('SELECT video FROM job').fetchone()[0], 'abcdefghijk')
        with patch.object(server, 'DATA', self.root):
            self.assertEqual(server.youtube_links([NAME]), {NAME: 'https://youtu.be/abcdefghijk'})

    def test_invalid_video_id_is_not_public(self):
        self.worker.db.execute('INSERT INTO job(name,payload,video) VALUES (?,?,?)',
                               (NAME, json.dumps({}), 'invalid'))
        self.worker.db.commit()
        with patch.object(server, 'DATA', self.root):
            self.assertEqual(server.youtube_links([NAME]), {})


if __name__ == '__main__':
    unittest.main()
