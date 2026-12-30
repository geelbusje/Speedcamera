"""Read-only queue tests with recordings and the scanner's completion schema."""
import importlib.util
import os
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('queue_server', Path(__file__).with_name('server.py'))
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)


class TestVideoQueue(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / 'video-source'
        self.folder.mkdir()
        self.database = Path(temp.name) / 'measurements.sqlite'
        self.db = sqlite3.connect(self.database)
        self.addCleanup(self.db.close)
        self.db.executescript('''PRAGMA journal_mode=WAL;
            CREATE TABLE video_file(path TEXT, channel INTEGER, size INTEGER, mtime_ns INTEGER, source TEXT,
                PRIMARY KEY(path, channel));
            CREATE TABLE video_source(source TEXT PRIMARY KEY, config TEXT, channel INTEGER, start TEXT);
        ''')

    def recording(self, name, content=b'video'):
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    def complete(self, path, channel=1, source='source'):
        info = path.stat()
        with self.db:
            self.db.execute('INSERT OR IGNORE INTO video_source VALUES (?, ?, ?, ?)', (source, '{}', channel, 'time'))
            self.db.execute('INSERT OR REPLACE INTO video_file VALUES (?, ?, ?, ?, ?)',
                            (str(path.resolve()), channel, info.st_size, info.st_mtime_ns, source))

    def pending(self):
        return server.count_pending_videos(self.folder, self.database)

    def test_completed_and_pending_in_nested_folders(self):
        done = self.recording('20261230T100000.mp4')
        self.complete(done)
        pending = self.recording('nested/20261230T100100.MP4')
        self.recording('20261230T100200.avi')
        self.recording('20261230T100300.txt')
        self.recording('not-a-recording.mp4')
        self.recording('20261330T100400.mp4')
        self.recording('20261230T100500.mp4', b'')
        self.assertEqual(self.pending(), 2)
        self.complete(pending, source='other')
        self.assertEqual(self.pending(), 1)
        self.assertEqual(self.db.execute('SELECT count(*) FROM video_file').fetchone()[0], 2)

    def test_changed_files_wrong_channel_and_deleted_sources(self):
        path = self.recording('20261230T100000.mp4')
        self.complete(path)
        self.assertEqual(self.pending(), 0)
        path.write_bytes(b'changed content')
        self.assertEqual(self.pending(), 1)
        self.complete(path)
        info = path.stat()
        os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns + 1000000000))
        self.assertEqual(self.pending(), 1)
        self.complete(path, channel=2)
        self.assertEqual(self.pending(), 1)
        self.complete(path)
        self.assertEqual(self.pending(), 0)
        with self.db:
            self.db.execute('DELETE FROM video_source')
        self.assertEqual(self.pending(), 1)
        path.unlink()
        self.assertEqual(self.pending(), 0)

    def test_unavailable_not_reported_as_empty_and_cache_expiry(self):
        with patch.dict(os.environ, VIDEO_FOLDER=str(self.folder), MEASUREMENT_DB=str(self.database), VIDEO_CHANNEL='1'), \
             patch.object(server, 'video_queue', {'pending': None, 'updated': None}):
            server.refresh_video_queue()
            self.assertEqual(server.video_queue_status()['pending'], 0)
            self.folder.rmdir()
            server.refresh_video_queue()
            self.assertIsNone(server.video_queue_status()['pending'])
            server.video_queue.update(pending=5, updated=time.time() - 181)
            self.assertIsNone(server.video_queue_status()['pending'])


if __name__ == '__main__':
    unittest.main()
