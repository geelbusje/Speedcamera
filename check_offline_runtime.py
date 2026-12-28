"""Exercise real decoding, both detection models and photo storage without internet."""
import io
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import sys
import tempfile
from datetime import datetime, timezone

base = Path(__file__).resolve().parent
sys.path.insert(0, str(base / 'data' / 'lib'))
os.environ['OFFLINE'] = '1'
os.environ['MODEL_DIR'] = str(base / 'data' / 'model')


def block_network(*args, **kwargs):
    raise AssertionError('Network is forbidden in the offline runtime test')


socket.socket.connect = block_network
socket.create_connection = block_network
import av
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageOps
import nas

nas.av, nas.Image, nas.ImageDraw, nas.ImageFont = av, Image, ImageDraw, ImageFont
nas.ImageFilter, nas.ImageOps = ImageFilter, ImageOps
nas.recognition = nas.VehicleRecognition()
assert nas.recognition.night_net is not None, 'Night model failed to load'
for light in (0, 180):
    result = nas.recognition.traffic(Image.new('RGB', (800, 600), (light,) * 3),
                                     [[100, 320], [350, 320]], nas.LightMode(), 0)
    assert not result[0], 'Unexpected detection in a blank image'

with tempfile.TemporaryDirectory(prefix='straatmeter-check-') as folder:
    nas.ROOT = Path(folder)
    nas.photos = nas.ROOT / 'fotos'
    nas.photos.mkdir()
    nas.archive = nas.open_archive()
    try:
        path = nas.ROOT / 'test.mp4'
        with av.open(str(path), 'w') as container:
            stream = container.add_stream('libx264', rate=10)
            stream.width, stream.height, stream.pix_fmt = 800, 600, 'yuv420p'
            for index in range(20):
                frame = av.VideoFrame.from_ndarray(np.full((600, 800, 3), 180, dtype=np.uint8), format='rgb24')
                for packet in stream.encode(frame):
                    container.mux(packet)
            for packet in stream.encode():
                container.mux(packet)
        job = nas.VideoImport(nas)
        job.update(added=0, matched=0, repeated=0, photos=0, without_photo=0)
        config = {'points': [[100, 320], [350, 320]], 'meters': 10}
        now = datetime.now(timezone.utc)
        job.process(path, 'runtime-test', (config, 1, now, False))
        result = job.status()
        assert result['state'] == 'done', result
        assert result['frames'] == 20, result
        assert result['added'] == 0, result
        # Test the actual JPEG/metadata path in this disposable database only.
        test_frame = av.VideoFrame.from_ndarray(np.full((600, 800, 3), 180, dtype=np.uint8), format='rgb24')
        job.save('photo-test', 2, config, 1, now, 1, 'A-B',
                 (1, test_frame, 7, (200, 200, 400, 400), False), False, False)
        photo = nas.archive.execute('SELECT * FROM photo').fetchone()
        assert photo and photo['speed'] == 36
        with Image.open(nas.photos / photo['name']) as image:
            image.verify()
        print(json.dumps({'offline_network_blocked': True, 'day_model': True, 'night_model': True,
                          'decoded_frames': result['frames'], 'jpeg_and_database': True,
                          'versions': {'av': av.__version__, 'opencv': cv2.__version__, 'numpy': np.__version__}}))
    finally:
        nas.archive.close()
