"""Verify native frames, PTS and decoder flushing for H.264 and H.265."""
import hashlib
from pathlib import Path
import tempfile
import unittest

import av
import numpy as np

from benchmark_decoder_threads import decode


class DecoderThreads(unittest.TestCase):
    def assert_codec_preserves_frames(self, codec):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'frames.mp4'
            rng = np.random.default_rng(5431)
            with av.open(str(path), 'w') as container:
                stream = container.add_stream(codec, rate=25)
                stream.width, stream.height, stream.pix_fmt = 160, 96, 'yuv420p'
                if codec == 'libx265':
                    stream.options = {'preset': 'ultrafast', 'x265-params': 'bframes=3:pools=1:frame-threads=1:log-level=error'}
                else:
                    stream.options = {'preset': 'veryfast', 'bf': '3'}
                for _ in range(40):
                    pixels = rng.integers(0, 256, (96, 160, 3), dtype=np.uint8)
                    for packet in stream.encode(av.VideoFrame.from_ndarray(pixels, format='rgb24')):
                        container.mux(packet)
                for packet in stream.encode():
                    container.mux(packet)
            source = hashlib.sha256(path.read_bytes()).hexdigest()
            with av.open(str(path)) as container:
                self.assertTrue(container.streams.video[0].codec_context.has_b_frames)
            before = decode(path, 'SLICE', 2, pixels=True)[1]
            self.assertEqual(len(before), 40)
            self.assertTrue(all(b[0] > a[0] for a, b in zip(before, before[1:])))
            for threads in (2, 4):
                with self.subTest(codec=codec, threads=threads):
                    after = decode(path, 'AUTO', threads, pixels=True)[1]
                    self.assertEqual(after, before)
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), source)

    def test_h264_preserves_all_pixels_and_timestamps(self):
        self.assert_codec_preserves_frames('libx264')

    def test_h265_preserves_all_pixels_and_timestamps(self):
        self.assert_codec_preserves_frames('libx265')


if __name__ == '__main__':
    unittest.main()
