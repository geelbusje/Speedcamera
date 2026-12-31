"""Compare a previous checkout with current code using synthetic data only.

Run: python benchmark_processing.py --baseline /path/to/previous/checkout
No camera, NAS service, production database or network is accessed.
"""
import argparse
import ast
from contextlib import closing, redirect_stdout
from functools import lru_cache
import hashlib
import importlib.util
import io
import json
import math
from pathlib import Path
import random
import sqlite3
import statistics
import tempfile
import threading
import time
from types import SimpleNamespace
from datetime import datetime, timezone

import nas
from offline_video import VideoImport


def definitions(path):
    tree = ast.parse(path.read_text())
    names = {'recognition_features', 'learned_label', 'classify_vehicle'}
    nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
    scope = {'json': json, 'math': math, 'lru_cache': lru_cache, 'COLORS': nas.COLORS}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), 'exec'), scope)
    statements = [node.value for node in ast.walk(tree) if isinstance(node, ast.Constant)
                  and isinstance(node.value, str)]
    query = next(sql for sql in statements if 'SELECT features, color, vehicle FROM recognition' in sql)
    index = next((sql for sql in statements if 'CREATE INDEX IF NOT EXISTS recognition_labelled' in sql), None)
    return scope, query, index


def timed(action, repetitions):
    action()
    groups = []
    for _ in range(5):
        start = time.perf_counter()
        for _ in range(repetitions):
            action()
        groups.append((time.perf_counter() - start) / repetitions)
    return statistics.median(groups)


def comparison(before, after):
    return {'before_ms': round(before * 1000, 3), 'after_ms': round(after * 1000, 3),
            'speedup': round(before / after, 2)}


def pipeline_result(importer, path):
    import av
    import numpy as np
    seen, selected = [], []
    with closing(sqlite3.connect(':memory:')) as db:
        db.row_factory = sqlite3.Row
        db.executescript('''CREATE TABLE measurement(name TEXT PRIMARY KEY, speed, channel, direction, photo_status, dark);
            CREATE TABLE photo(name TEXT PRIMARY KEY, speed);''')

        def traffic(image, points, light, stamp):
            seen.append((stamp, hashlib.sha256(image.tobytes()).hexdigest()))
            positions = [50 + stamp * 100, 750 - stamp * 130]
            return [(0.9, 7, (x-25, 260, x+25, 340)) for x in positions if 0 < x < 800], stamp >= 3, False

        def save_photo(selection, config, passage, channel, now, name, speed):
            quality, frame, kind, box, dark = selection
            selected.append((quality, frame.pts, kind, box, dark,
                             hashlib.sha256(frame.to_image().tobytes()).hexdigest()))
            with db:
                db.execute('INSERT INTO photo VALUES (?,?)', (name, speed))
            return 'saved'

        app = SimpleNamespace(archive=db, PHOTO_LOCK=threading.Lock(), av=av,
            recognition=SimpleNamespace(traffic=traffic, motion=None, np=np),
            VehicleTracker=nas.VehicleTracker, LightMode=nas.LightMode, save_photo=save_photo)
        job = importer(app)
        job.update(added=0, matched=0, repeated=0, photos=0, without_photo=0)
        config = {'points': [[100, 320], [350, 320]], 'meters': 11.6}
        with redirect_stdout(io.StringIO()):
            job.process(path, 'synthetic-source', (config, 1, datetime(2026, 12, 27, tzinfo=timezone.utc), False), False)
        if job.status()['state'] != 'done':
            raise RuntimeError(job.status())
        return {'seen': seen, 'selected': selected,
                'measurements': [tuple(row) for row in db.execute('SELECT * FROM measurement ORDER BY name')],
                'passages': [tuple(row) for row in db.execute('SELECT * FROM video_passage ORDER BY offset_us')]}


def pipeline_parity(baseline):
    import av
    import numpy as np
    spec = importlib.util.spec_from_file_location('baseline_video_import', baseline / 'offline_video.py')
    old_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(old_module)
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / '20261227T120000.mp4'
        with av.open(str(path), 'w') as container:
            stream = container.add_stream('libx264', rate=30)
            stream.width, stream.height, stream.pix_fmt = 1280, 720, 'yuv420p'
            stream.options = {'preset': 'ultrafast', 'crf': '20'}
            pixels = np.zeros((720, 1280, 3), dtype=np.uint8)
            for i in range(180):
                pixels[:, :, 0] = i
                pixels[:, :, 1] = np.arange(1280, dtype=np.uint16) % 256
                frame = av.VideoFrame.from_ndarray(pixels, format='rgb24')
                for packet in stream.encode(frame):
                    container.mux(packet)
            for packet in stream.encode():
                container.mux(packet)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        before = pipeline_result(old_module.VideoImport, path)
        after = pipeline_result(VideoImport, path)
        assert before == after, 'Video frames, timestamps, measurements or selected photos differ'
        assert digest == hashlib.sha256(path.read_bytes()).hexdigest(), 'Source changed'
        assert after['measurements'], 'The test must exercise actual passages'
        return {'frames': len(after['seen']), 'passages': len(after['measurements']),
                'measurements': [{'speed_kmh': row[1], 'direction': row[3]} for row in after['measurements']],
                'identical_measurements_and_selected_frames': True,
                'source_unchanged': True, 'detector': 'deterministic test detections; no AI accuracy benchmark'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', required=True, type=Path)
    args = parser.parse_args()
    before, old_query, _ = definitions(args.baseline / 'nas.py')
    after, new_query, index = definitions(Path(nas.__file__))
    rng = random.Random(5431)
    samples = [{'features': json.dumps([[rng.random() for _ in range(13)],
                                       [rng.random() for _ in range(97)]]),
                'color': 'Groen', 'vehicle': 'Tractor'} for _ in range(200)]
    cases = [(7, json.loads(sample['features'])[0], json.loads(sample['features'])[1], 180, samples)
             for sample in samples[:30]]
    assert [before['classify_vehicle'](*case) for case in cases] == [after['classify_vehicle'](*case) for case in cases]
    old_label = timed(lambda: before['classify_vehicle'](*cases[0]), 20)
    new_label = timed(lambda: after['classify_vehicle'](*cases[0]), 20)
    with closing(sqlite3.connect(':memory:')) as db:
        db.execute('CREATE TABLE recognition(name TEXT PRIMARY KEY,features TEXT,color TEXT,vehicle TEXT)')
        db.executemany('INSERT INTO recognition VALUES (?,?,?,?)',
                       [(str(i), sample['features'], sample['color'], sample['vehicle']) for i, sample in enumerate(samples)])
        db.executemany('INSERT INTO recognition VALUES (?, ?, NULL, NULL)',
                       [(str(i), '[[0],[0]]') for i in range(200, 50200)])
        expected = db.execute(old_query).fetchall()
        old_lookup = timed(lambda: db.execute(old_query).fetchall(), 20)
        db.execute(index)
        assert db.execute(new_query).fetchall() == expected
        new_lookup = timed(lambda: db.execute(new_query).fetchall(), 20)
        plan = [row[3] for row in db.execute('EXPLAIN QUERY PLAN ' + new_query)]
    report = {'environment': 'local synthetic benchmark, not QNAP throughput',
              'archive': {'unlabelled': 50000, 'labelled': 200},
              'archive_lookup': comparison(old_lookup, new_lookup),
              'classification_200_examples_warm_cache': comparison(old_label, new_label),
              'identical_labels_cases': len(cases), 'query_plan': plan,
              'pipeline_parity': pipeline_parity(args.baseline)}
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
