import io
import json
import os
import sqlite3
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import nas
from offline_video import VideoImport, video_options, filename_time, clear_old_measurements_once


class OfflineVideoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        db = sqlite3.connect(':memory:')
        db.row_factory = sqlite3.Row
        self.addCleanup(db.close)
        db.executescript('''
            CREATE TABLE measurement(name TEXT PRIMARY KEY, speed, channel, direction, photo_status, dark);
            CREATE TABLE photo(name TEXT PRIMARY KEY, speed);
        ''')
        self.app = SimpleNamespace(archive=db, PHOTO_LOCK=threading.Lock(), ROOT=Path(self.tmp.name),
                                   recognition=Mock(), calibration=nas.calibration,
                                   VehicleTracker=nas.VehicleTracker, LightMode=nas.LightMode)
        self.app.save_photo = Mock(side_effect=self.photo)
        self.job = VideoImport(self.app)
        self.job.update(added=0, matched=0, repeated=0, photos=0, without_photo=0)
        self.config = {'points': [[100, 320], [350, 320]], 'meters': 10}
        self.start = datetime(2026, 12, 27, tzinfo=timezone.utc)

    def photo(self, selection, config, passage, channel, now, name, speed):
        with self.app.archive:
            self.app.archive.execute('INSERT INTO photo VALUES (?,?)', (name, speed))
        return 'saved'

    def save(self, seconds=2, source='source', merge=False, selection=True):
        self.job.save(source, seconds, self.config, 1, self.start, 1, 'A-B', selection, False, merge)

    def test_filename_time_is_local_amsterdam_or_explicit_utc(self):
        self.assertEqual(filename_time(Path('camera_20261227T234251.mp4')),
                         datetime(2026, 12, 27, 22, 42, 51, tzinfo=timezone.utc))
        self.assertEqual(filename_time(Path('camera_20260727T234251.mp4')),
                         datetime(2026, 7, 27, 21, 42, 51, tzinfo=timezone.utc))
        self.assertEqual(filename_time(Path('20261227T234251Z.mp4')),
                         datetime(2026, 12, 27, 23, 42, 51, tzinfo=timezone.utc))
        for filename in ('wrong.mp4', '20261327T234251.mp4'):
            with self.assertRaises(ValueError):
                filename_time(Path(filename))

    def test_reset_erases_only_derived_data_once(self):
        db = self.app.archive
        db.executescript('CREATE TABLE migration(name TEXT PRIMARY KEY); CREATE TABLE recognition(name TEXT);')
        photos = self.app.ROOT / 'fotos'
        photos.mkdir()
        (photos / 'old.jpg').write_bytes(b'old')
        (photos / 'orphan.tmp').write_bytes(b'old')
        original = self.app.ROOT / '20261227T234251.mp4'
        original.write_bytes(b'original')
        calibration = self.app.ROOT / 'metingen.json'
        calibration.write_text(json.dumps({'1': self.config}))
        self.save()
        db.execute('INSERT INTO recognition VALUES (?)', ('old.jpg',))
        db.execute('INSERT INTO video_source VALUES (?,?,?,?)', ('old', '{}', 1, self.start.isoformat()))
        db.execute('INSERT INTO video_file VALUES (?,?,?,?,?)', ('old', 1, 1, 1, 'old'))
        db.commit()
        self.assertTrue(clear_old_measurements_once(self.app))
        self.assertEqual(list(photos.iterdir()), [])
        for table in ('measurement', 'photo', 'recognition', 'video_source', 'video_file', 'video_passage'):
            self.assertEqual(db.execute('SELECT count(*) FROM ' + table).fetchone()[0], 0)
        self.assertEqual(original.read_bytes(), b'original')
        self.assertEqual(json.loads(calibration.read_text()), {'1': self.config})
        self.save()
        (photos / 'new.jpg').write_bytes(b'new')
        self.assertFalse(clear_old_measurements_once(self.app))
        self.assertTrue((photos / 'new.jpg').exists())
        self.assertEqual(db.execute('SELECT count(*) FROM measurement').fetchone()[0], 1)

    def test_folder_processing_uses_filename_and_caches_completion(self):
        path = self.app.ROOT / 'camera_20261227T234251.mp4'
        path.write_bytes(b'video')
        self.app.load_json = Mock(return_value={'1': {**self.config, 'meters': 11.6}})
        def process(path, source, options, remove_source):
            self.assertEqual(options[2], datetime(2026, 12, 27, 22, 42, 51, tzinfo=timezone.utc))
            self.assertEqual(options[0]['meters'], 11.6)
            self.assertFalse(remove_source)
            self.job.update(state='done')
        self.job.process = Mock(side_effect=process)
        self.assertTrue(self.job.import_path(path))
        self.assertTrue(self.job.import_path(path))
        self.job.process.assert_called_once()
        self.assertTrue(path.exists())
        self.assertEqual(self.app.archive.execute('SELECT count(*) FROM video_file').fetchone()[0], 1)

    def test_measurement_photo_and_repeat(self):
        self.save()
        self.save()
        row = self.app.archive.execute('SELECT * FROM measurement').fetchone()
        self.assertEqual(row['speed'], 36)
        self.assertEqual(row['photo_status'], 'saved')
        self.assertEqual(self.app.archive.execute('SELECT count(*) FROM measurement').fetchone()[0], 1)
        self.assertEqual(self.job.status()['repeated'], 1)
        self.app.save_photo.assert_called_once()

    def test_simultaneous_vehicles_stay_separate(self):
        self.save(seconds=2)
        self.save(seconds=2.000001)
        self.assertEqual(self.app.archive.execute('SELECT count(*) FROM measurement').fetchone()[0], 2)

    def test_merge_repairs_photo_preserves_speed(self):
        name = '20261227T000002000000Z-abcd1234.jpg'
        self.app.archive.execute('INSERT INTO measurement VALUES (?,?,?,?,?,?)', (name, 35, 1, 'A-B', 'unavailable', 0))
        self.save(merge=True)
        self.assertEqual(self.app.archive.execute('SELECT count(*) FROM measurement').fetchone()[0], 1)
        self.assertEqual(self.app.archive.execute('SELECT speed FROM photo').fetchone()[0], 35)
        self.assertEqual(self.job.status()['matched'], 1)
        self.assertEqual(self.app.save_photo.call_args.args[4], self.start.replace(second=2))

    def test_ambiguous_merge_does_not_remove_vehicle(self):
        for suffix in ('abcd1234', 'abcd5678'):
            self.app.archive.execute('INSERT INTO measurement VALUES (?,?,?,?,?,?)',
                ('20261227T000002000000Z-' + suffix + '.jpg', 36, 1, 'A-B', 'unavailable', 0))
        self.save(merge=True)
        self.assertEqual(self.app.archive.execute('SELECT count(*) FROM measurement').fetchone()[0], 3)

    def test_person_has_measurement_without_photo(self):
        self.save(selection=None)
        self.assertEqual(self.app.archive.execute('SELECT photo_status FROM measurement').fetchone()[0], 'person')
        self.app.save_photo.assert_not_called()

    def test_recover_after_photo_failure(self):
        self.app.save_photo.side_effect = OSError('disk full')
        with self.assertRaises(OSError):
            self.save()
        self.app.save_photo.side_effect = self.photo
        self.save()
        self.assertEqual(self.app.archive.execute('SELECT count(*) FROM measurement').fetchone()[0], 1)
        self.assertEqual(self.app.archive.execute('SELECT count(*) FROM photo').fetchone()[0], 1)

    def test_invalid_calibration_and_time(self):
        value = {**self.config, 'channel': 1, 'start': self.start.isoformat()}
        self.assertEqual(video_options(value, nas.calibration)[2], self.start)
        for change in ({'meters': float('nan')}, {'points': [[100, 320], [100, 400]]},
                       {'start': '2026-12-27T00:00'}, {'channel': True}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                video_options({**value, **change}, nas.calibration)

    def test_truncated_upload_is_cleaned(self):
        options = {**self.config, 'channel': 1, 'start': self.start.isoformat()}
        handler = Mock(headers={'Content-Length': '20', 'X-Video-Options': json.dumps(options)},
                       rfile=io.BytesIO(b'short'))
        self.job.upload(handler)
        self.assertEqual(self.job.status()['state'], 'error')
        self.assertFalse(self.job.busy)
        self.assertFalse((self.app.ROOT / 'video-import.part').exists())
        self.assertEqual(handler.reply.call_args.args[2], 400)

    def test_pipeline_uses_video_time_and_all_frames(self):
        from PIL import Image
        import numpy as np
        frames = []
        for i in range(13):
            frame = Mock(pts=100 + i, time_base=.1)
            frame.reformat.return_value.to_image.return_value = Image.new('RGB', (800, 600))
            frames.append(frame)
        container = Mock()
        container.__enter__ = Mock(return_value=container)
        container.__exit__ = Mock(return_value=False)
        container.streams.video = [SimpleNamespace(duration=13, time_base=.1)]
        container.decode.return_value = iter(frames)
        self.app.av = SimpleNamespace(open=Mock(return_value=container))
        self.app.recognition.np = np
        self.app.recognition.motion = None
        def traffic(image, points, light, stamp):
            x = 50 + stamp * 300
            return [(0.9, 7, (x-25, 260, x+25, 340))], False, False
        self.app.recognition.traffic.side_effect = traffic
        path = self.app.ROOT / 'video-import.part'
        path.write_bytes(b'fake container')
        self.job.process(path, 'source', (self.config, 1, self.start, False))
        self.assertEqual(self.job.status()['state'], 'done', self.job.status())
        self.assertEqual(self.job.status()['frames'], 13)
        self.assertEqual(self.app.archive.execute('SELECT speed FROM measurement').fetchone()[0], 43)
        self.assertEqual(self.app.recognition.traffic.call_count, 13)
        profile = self.job.status()['performance']
        self.assertGreater(profile['wall_seconds'], 0)
        self.assertGreater(profile['frames_per_second'], 0)
        self.assertEqual(set(profile['stages_seconds']), {'decode', 'prepare', 'recognition', 'tracking', 'save'})
        self.assertTrue(all(value >= 0 for value in profile['stages_seconds'].values()))
        self.assertFalse(path.exists())

    def run_mocked_frames(self, stamps, cancel=False):
        from PIL import Image
        import numpy as np
        from fractions import Fraction
        frames = []
        for stamp in stamps:
            frame = Mock(pts=stamp, time_base=Fraction(1, 10))
            frame.reformat.return_value.to_image.return_value = Image.new('RGB', (800, 600))
            frames.append(frame)
        container = Mock()
        container.__enter__ = Mock(return_value=container)
        container.__exit__ = Mock(return_value=False)
        container.streams.video = [SimpleNamespace(duration=None, time_base=Fraction(1, 10))]
        container.decode.return_value = iter(frames)
        self.app.av = SimpleNamespace(open=Mock(return_value=container))
        self.app.recognition.np = np
        self.app.recognition.motion = None
        def traffic(*args):
            if cancel:
                self.job.cancel.set()
            return [], False, False
        self.app.recognition.traffic.side_effect = traffic
        path = self.app.ROOT / 'video-import.part'
        path.write_bytes(b'fake container')
        self.job.process(path, 'source', (self.config, 1, self.start, False), False)
        self.assertTrue(path.exists())
        self.assertFalse(self.job.busy)
        return self.job.status()

    def test_profile_does_not_hide_invalid_timestamps(self):
        status = self.run_mocked_frames([10, 10])
        self.assertEqual(status['state'], 'error')
        self.assertIn('Videotijdstempels lopen niet op', status['error'])
        self.assertEqual(status['frames'], 1)

    def test_cancellation_keeps_exact_final_frame_count(self):
        status = self.run_mocked_frames([10, 11, 12], cancel=True)
        self.assertEqual(status['state'], 'cancelled')
        self.assertEqual(status['frames'], 1)
        self.assertEqual(self.app.recognition.traffic.call_count, 1)

    def test_auto_decoder_uses_two_threads_by_default(self):
        with patch.dict(os.environ, VIDEO_DECODE_THREADS='2'):
            os.environ.pop('VIDEO_DECODE_THREAD_TYPE', None)
            status = self.run_mocked_frames([10, 11])
        self.assertEqual(status['state'], 'done')
        self.assertEqual(status['performance']['decoder'], {'thread_type': 'AUTO', 'threads': 2})

    def test_decoder_threads_are_bounded(self):
        with patch.dict(os.environ, VIDEO_DECODE_THREAD_TYPE='AUTO', VIDEO_DECODE_THREADS='100'):
            status = self.run_mocked_frames([10, 11])
        self.assertEqual(status['performance']['decoder']['threads'], 4)

    def test_slice_decoder_remains_available(self):
        with patch.dict(os.environ, VIDEO_DECODE_THREAD_TYPE='slice'):
            status = self.run_mocked_frames([10, 11])
        self.assertEqual(status['state'], 'done')
        self.assertEqual(status['frames'], 2)
        self.assertEqual(status['performance']['decoder']['thread_type'], 'SLICE')

    def test_invalid_thread_type_stops_before_processing_frames(self):
        with patch.dict(os.environ, VIDEO_DECODE_THREAD_TYPE='invalid'):
            status = self.run_mocked_frames([10, 11])
        self.assertEqual(status['state'], 'error')
        self.assertIn('VIDEO_DECODE_THREAD_TYPE', status['error'])
        self.app.recognition.traffic.assert_not_called()

    def test_offline_missing_model_never_downloads(self):
        fake_cv = SimpleNamespace(setNumThreads=Mock())
        with patch.dict('sys.modules', {'cv2': fake_cv}), patch.object(nas, 'ROOT', self.app.ROOT), \
             patch.object(nas, 'OFFLINE', True), patch.object(nas, 'urlopen') as network:
            with self.assertRaises(FileNotFoundError):
                nas.VehicleRecognition()
            network.assert_not_called()


if __name__ == '__main__':
    unittest.main()

