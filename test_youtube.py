import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from fractions import Fraction
from pathlib import Path
from unittest.mock import Mock, patch

import youtube_upload as yt


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name)
        self.source = self.data / 'videos'
        self.source.mkdir()
        self.worker = yt.Worker(self.data, self.source)
        self.addCleanup(self.worker.db.close)
        self.name = '20261229T120000000000Z-12345678.jpg'
        self.payload = {'name': self.name, 'speed': 40, 'direction': 'A-B', 'offset_us': 8000000,
                        'config': json.dumps({'meters': 11.6}), 'path': str(self.source / 'recording.mp4')}
        (self.data / 'fotos').mkdir()
        (self.data / 'fotos' / self.name).write_bytes(b'same annotated speed photo')
        yt.private_json(self.worker.root / 'settings.json', {'enabled': True, 'since': '20261229T110000000000Z'})
        yt.private_json(self.worker.root / 'token.json', {'placeholder': 'mocked only'})

    def enqueue(self):
        with self.worker.db:
            self.worker.db.execute('INSERT INTO job(name,payload) VALUES (?,?)', (self.name, json.dumps(self.payload)))
        return self.row()

    def row(self):
        return self.worker.db.execute('SELECT * FROM job WHERE name=?', (self.name,)).fetchone()

    def api(self):
        api = Mock()
        api.verify_channel.return_value = 'channel'
        api.playlist.return_value = 'playlist'
        api.begin.return_value = 'https://www.googleapis.com/upload/youtube/v3/videos?upload_id=test'
        api.resume.return_value = 'abcdefghijk'
        self.worker.api = api
        return api

    def test_collection_strict_threshold_cutoff_completed_files_and_idempotence(self):
        with closing(sqlite3.connect(self.worker.database)) as db:
            db.executescript('''CREATE TABLE measurement(name TEXT PRIMARY KEY,speed,channel,direction,photo_status);
                CREATE TABLE video_passage(source,offset_us,name);
                CREATE TABLE video_source(source,config,channel,start);
                CREATE TABLE video_file(path,channel,size,mtime_ns,source);''')
            for index, (speed, stamp, status, complete) in enumerate([
                    (35, '120000', 'saved', True), (36, '120001', 'saved', True),
                    (70, '100000', 'saved', True), (60, '120002', 'person', True),
                    (50, '120003', 'saved', False), (39.9, '120004', 'saved', True),
                    (40, '120005', 'saved', True), (41, '120006', 'saved', True)]):
                name = '20261229T' + stamp + '000000Z-12345678.jpg'
                source = str(index)
                db.execute('INSERT INTO measurement VALUES (?,?,1,?,?)', (name, speed, 'A-B', status))
                db.execute('INSERT INTO video_passage VALUES (?,?,?)', (source, 1000000, name))
                db.execute('INSERT INTO video_source VALUES (?,?,1,?)', (source, '{"meters":11.6}', 'start'))
                if complete:
                    db.execute('INSERT INTO video_file VALUES (?,1,1,1,?)', ('recording.mp4', source))
            db.commit()
        before = self.worker.database.read_bytes()
        self.worker.collect('20261229T110000000000Z')
        self.worker.collect('20261229T110000000000Z')
        jobs = self.worker.db.execute('SELECT payload FROM job ORDER BY name').fetchall()
        self.assertEqual([json.loads(row[0])['speed'] for row in jobs], [40, 41])
        self.assertEqual(self.worker.database.read_bytes(), before)

    def test_old_automatic_queue_below_40_is_skipped_but_manual_is_allowed(self):
        self.payload['speed'] = 39
        self.enqueue()
        with patch.object(self.worker, 'collect'), patch.object(self.worker, 'process') as process:
            self.worker.tick()
            process.assert_not_called()
            requests = self.worker.root / 'requests'
            requests.mkdir()
            (requests / self.name).touch()
            self.worker.tick()
            self.assertTrue(process.call_args.kwargs['manual'])

    def test_automatic_queue_includes_exactly_40(self):
        self.enqueue()
        with patch.object(self.worker, 'collect'), patch.object(self.worker, 'process') as process:
            self.worker.tick()
            process.assert_called_once()
            self.assertFalse(process.call_args.kwargs['manual'])

    def test_default_and_pause_make_no_network_calls(self):
        self.enqueue()
        api = self.api()
        (self.worker.root / 'settings.json').unlink()
        self.worker.tick()
        self.assertEqual(api.mock_calls, [])
        self.assertEqual(yt.read_json(self.worker.root / 'status.json')['state'], 'paused')

    def test_video_is_not_reuploaded_when_playlist_or_thumbnail_fails(self):
        row = self.enqueue()
        api = self.api()
        api.add_to_playlist.side_effect = yt.UploadError('YouTube HTTP 503')
        def encode(job, output, source):
            output.write_bytes(b'clip bytes')
        with patch.object(yt, 'make_clip', side_effect=encode) as maker:
            with self.assertRaises(yt.UploadError):
                self.worker.process(row)
            self.assertEqual(self.row()['video'], 'abcdefghijk')
            api.add_to_playlist.side_effect = None
            api.thumbnail.side_effect = yt.UploadError('YouTube verwerkt de video nog')
            with self.assertRaises(yt.UploadError):
                self.worker.process(self.row())
            api.thumbnail.side_effect = None
            self.worker.process(self.row())
            self.assertEqual(maker.call_count, 1)
        self.assertEqual(api.begin.call_count, 1)
        self.assertEqual(api.resume.call_count, 1)
        self.assertEqual(self.row()['done'], 1)
        api.thumbnail.assert_called_with('abcdefghijk', self.data / 'fotos' / self.name)

    def test_wrong_channel_stops_before_encode_or_upload(self):
        api = self.api()
        api.verify_channel.side_effect = yt.UploadError('Verkeerd kanaal')
        with patch.object(yt, 'make_clip') as maker, self.assertRaises(yt.UploadError):
            self.worker.process(self.enqueue())
        maker.assert_not_called()
        api.begin.assert_not_called()

    def test_resume_uses_persisted_session_and_never_reencodes(self):
        self.enqueue()
        self.worker.update(self.name, session='https://www.googleapis.com/upload/youtube/v3/videos?upload_id=old')
        clip = self.worker.root / (yt.hashlib.sha256(self.name.encode()).hexdigest() + '.mp4')
        clip.write_bytes(b'original upload bytes')
        api = self.api()
        with patch.object(yt, 'make_clip') as maker:
            self.worker.process(self.row())
        maker.assert_not_called()
        api.begin.assert_not_called()
        api.resume.assert_called_once()
        self.assertFalse(clip.exists())

    def test_clip_keeps_passage_timing_and_source_bytes(self):
        import av
        import numpy as np
        path = self.source / 'recording.mp4'
        with av.open(str(path), 'w') as video:
            stream = video.add_stream('libx264', rate=25)
            stream.width, stream.height, stream.pix_fmt = 320, 180, 'yuv420p'
            stream.options = {'preset': 'ultrafast'}
            for index in range(375):
                pixels = np.full((180, 320, 3), index % 255, dtype=np.uint8)
                frame = av.VideoFrame.from_ndarray(pixels, format='rgb24')
                frame.pts = index + 250  # Source starts at 10 seconds, not zero.
                frame.time_base = Fraction(1, 25)
                for packet in stream.encode(frame):
                    video.mux(packet)
            for packet in stream.encode():
                video.mux(packet)
        original = path.read_bytes()
        stat = path.stat()
        job = {**self.payload, 'path': str(path), 'size': stat.st_size, 'mtime_ns': stat.st_mtime_ns}
        output = self.data / 'clip.mp4'
        yt.make_clip(job, output, self.source)
        with av.open(str(output)) as clip:
            frames = list(clip.decode(video=0))
            stamps = [float(frame.pts * frame.time_base) for frame in frames]
            # 11.6 m / 40 km/h plus 3 seconds on each side = 7.044 seconds.
            self.assertAlmostEqual(stamps[0], 0)
            self.assertGreater(stamps[-1], 6.9)
            self.assertLess(stamps[-1], 7.1)
            self.assertTrue(all(b > a for a, b in zip(stamps, stamps[1:])))
            self.assertEqual((frames[0].width, frames[0].height), (320, 180))
            self.assertEqual(len(clip.streams.audio), 0)
        self.assertEqual(path.read_bytes(), original)
        with self.assertRaises(yt.UploadError):
            yt.make_clip({**job, 'size': 0}, output, self.source)
        with self.assertRaises(yt.UploadError):
            yt.make_clip(job, output, self.data / 'elsewhere')


    def test_hd_clip_preserves_source_resolution_and_frame_rate(self):
        import av
        from PIL import Image
        path = self.source / 'recording.mp4'
        with av.open(str(path), 'w') as video:
            stream = video.add_stream('libx264', rate=30)
            stream.width, stream.height, stream.pix_fmt = 1280, 720, 'yuv420p'
            stream.options = {'preset': 'ultrafast'}
            image = Image.new('RGB', (1280, 720), (90, 150, 210))
            for index in range(24):
                frame = av.VideoFrame.from_image(image)
                frame.pts = index
                frame.time_base = Fraction(1, 30)
                for packet in stream.encode(frame):
                    video.mux(packet)
            for packet in stream.encode():
                video.mux(packet)
        stat = path.stat()
        job = {**self.payload, 'path': str(path), 'offset_us': 500000,
               'size': stat.st_size, 'mtime_ns': stat.st_mtime_ns}
        output = self.data / 'hd.mp4'
        yt.make_clip(job, output, self.source)
        with av.open(str(output)) as clip:
            stream = clip.streams.video[0]
            self.assertEqual((stream.width, stream.height), (1280, 720))
            self.assertEqual(stream.average_rate, 30)
            self.assertEqual(sum(1 for _ in clip.decode(video=0)), 24)

    def test_photo_clip_preserves_original_resolution(self):
        import av
        from PIL import Image
        photo = self.data / 'speed.jpg'
        Image.new('RGB', (1280, 960), (100, 120, 130)).save(photo)
        output = self.data / 'photo.mp4'
        yt.make_photo_clip(photo, output)
        with av.open(str(output)) as clip:
            stream = clip.streams.video[0]
            self.assertEqual((stream.width, stream.height), (1280, 960))
            self.assertEqual(sum(1 for _ in clip.decode(video=0)), 50)


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.api = yt.YouTube(Path('/unused'))

    def test_unlisted_metadata_and_no_subscriber_notification(self):
        self.api.auth = Mock(return_value={'Authorization': 'test'})
        self.api.request = Mock(return_value=(200, {'Location': 'https://www.googleapis.com/upload/youtube/v3/videos?upload_id=id'}, b''))
        self.api.begin({'name': '20261229T120000000000Z-12345678.jpg', 'speed': 42, 'direction': 'B-A'}, 1024)
        args = self.api.request.call_args.args
        body = json.loads(args[2])
        self.assertEqual(body['status']['privacyStatus'], 'unlisted')
        self.assertIn('notifySubscribers=false', args[0])
        self.assertIn('13:00:00', body['snippet']['title'])
        self.assertIn('Afferden in', body['snippet']['title'])

    def test_playlist_existing_create_ambiguous_public_and_retry_membership(self):
        existing = {'id': 'playlist', 'snippet': {'title': yt.PLAYLIST, 'channelId': 'channel'},
                    'status': {'privacyStatus': 'unlisted'}}
        self.api.api = Mock(return_value={'items': [existing]})
        self.assertEqual(self.api.playlist('channel'), 'playlist')
        self.api.api.assert_called_once()
        self.api.api = Mock(side_effect=[{'items': []}, {'id': 'new'}])
        self.assertEqual(self.api.playlist('channel'), 'new')
        self.assertEqual(self.api.api.call_args.args[2]['status']['privacyStatus'], 'unlisted')
        self.api.api = Mock(return_value={'items': [existing, existing]})
        with self.assertRaises(yt.UploadError):
            self.api.playlist('channel')
        self.api.api = Mock(return_value={'items': [{**existing, 'status': {'privacyStatus': 'public'}}]})
        with self.assertRaises(yt.UploadError):
            self.api.playlist('channel')
        self.api.api = Mock(return_value={'items': [{'id': 'already-in-playlist'}]})
        self.api.add_to_playlist('playlist', 'abcdefghijk')
        self.api.api.assert_called_once()

    def test_resume_queries_remote_progress_after_lost_final_response(self):
        self.api.auth = Mock(return_value={'Authorization': 'test'})
        self.api.request = Mock(return_value=(200, {}, b'{"id":"abcdefghijk"}'))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'clip.mp4'
            path.write_bytes(b'test')
            self.assertEqual(self.api.resume('https://www.googleapis.com/upload/youtube/v3/videos?upload_id=id', path, lambda: True), 'abcdefghijk')
        self.api.request.assert_called_once()
        self.assertEqual(self.api.request.call_args.args[3]['Content-Range'], 'bytes */4')

    def test_partial_upload_resumes_from_remote_offset_instead_of_zero(self):
        self.api.auth = Mock(return_value={})
        self.api.request = Mock(side_effect=[(308, {'Range': 'bytes=0-2'}, b''), (200, {}, b'{"id":"abcdefghijk"}')])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'clip.mp4'
            path.write_bytes(b'abcdef')
            self.api.resume('session', path, lambda: True)
        self.assertEqual(self.api.request.call_args.args[2], b'def')
        self.assertEqual(self.api.request.call_args.args[3]['Content-Range'], 'bytes 3-5/6')

    def test_thumbnail_is_the_exact_gallery_photo_and_waits_for_processing(self):
        self.api.auth = Mock(return_value={})
        self.api.api = Mock(return_value={'items': [{'processingDetails': {'processingStatus': 'succeeded'}, 'status': {'privacyStatus': 'unlisted'}}]})
        self.api.request = Mock(return_value={})
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'speed.jpg'
            path.write_bytes(b'exact gallery jpeg')
            self.api.thumbnail('abcdefghijk', path)
            self.assertEqual(self.api.request.call_args.args[2], b'exact gallery jpeg')
            self.api.api.return_value = {'items': [{'processingDetails': {'processingStatus': 'processing'}}]}
            with self.assertRaises(yt.UploadError):
                self.api.thumbnail('abcdefghijk', path)
        self.api.request.assert_called_once()

    def test_thumbnail_above_two_mib_is_not_resized_or_recompressed(self):
        self.api.auth = Mock(return_value={})
        self.api.api = Mock(return_value={'items': [{'processingDetails': {'processingStatus': 'succeeded'}, 'status': {'privacyStatus': 'unlisted'}}]})
        self.api.request = Mock(return_value={})
        with tempfile.TemporaryDirectory() as folder:
            photo = Path(folder) / 'speed.jpg'
            data = b'original image bytes' + b'x' * (2 * 1024 * 1024)
            photo.write_bytes(data)
            self.api.thumbnail('abcdefghijk', photo)
            self.assertEqual(self.api.request.call_args.args[2], data)

    def test_credentials_cannot_follow_untrusted_upload_url(self):
        with self.assertRaises(yt.UploadError):
            self.api.request('https://example.com/upload', headers={'Authorization': 'secret'})


if __name__ == '__main__':
    unittest.main()

