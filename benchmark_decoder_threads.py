"""Read-only decoder experiment. No scanner, model, database or NAS changes.

Without an input path, generate a temporary synthetic single-slice H.264 video.
Run inside the scanner environment with an original clip to test that decoder.
"""
import argparse
import hashlib
import json
from pathlib import Path
import statistics
import tempfile
import time

import av


def synthetic_video(path):
    import numpy as np
    rng = np.random.default_rng(5431)
    background = rng.integers(0, 256, (1080, 1920, 3), dtype=np.uint8)
    with av.open(str(path), 'w') as container:
        stream = container.add_stream('libx264', rate=30)
        stream.width, stream.height, stream.pix_fmt = 1920, 1080, 'yuv420p'
        stream.options = {'preset': 'veryfast', 'crf': '23', 'x264-params': 'slices=1:threads=1'}
        for index in range(180):
            pixels = np.roll(background, index * 3, axis=1)
            frame = av.VideoFrame.from_ndarray(pixels, format='rgb24')
            for packet in stream.encode(frame):
                container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)


def decode(path, kind, threads, pixels=False):
    stamps = []
    started = time.perf_counter()
    with path.open('rb') as file, av.open(file, options={'protocol_whitelist': 'file,pipe'}) as container:
        stream = container.streams.video[0]
        stream.thread_count = threads
        stream.thread_type = kind
        for frame in container.decode(stream):
            item = (frame.pts, str(frame.time_base), frame.width, frame.height)
            if pixels:
                item += (hashlib.sha256(frame.to_ndarray(format='rgb24').tobytes()).hexdigest(),)
            stamps.append(item)
    return time.perf_counter() - started, stamps


def benchmark(path, synthetic):
    modes = [('SLICE', 2), ('AUTO', 1), ('AUTO', 2), ('AUTO', 4)]
    reference = decode(path, *modes[0], pixels=True)[1]
    if not reference:
        raise ValueError('No video frames')
    rows = []
    for mode, count in modes:
        _, frames = decode(path, mode, count, pixels=True)
        if frames != reference:
            raise ValueError(f'Pixel/timestamp mismatch for {mode}/{count}')
        timings = [decode(path, mode, count)[0] for _ in range(5)]
        rows.append({'mode': mode, 'threads': count, 'median_decode_seconds': statistics.median(timings),
                     'identical_pixels_timestamps_and_count': True})
    original = rows[0]['median_decode_seconds']
    for row in rows:
        row['speedup_decode_only'] = round(original / row['median_decode_seconds'], 3)
        row['median_decode_seconds'] = round(row['median_decode_seconds'], 6)
    return {'pyav': av.__version__, 'input': 'synthetic 1080p single-slice H.264' if synthetic else path.name,
            'frames': len(reference), 'results': rows,
            'scope': 'Local decoding only. Not a QNAP or end-to-end AI measurement.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('video', type=Path, nargs='?')
    args = parser.parse_args()
    if args.video:
        report = benchmark(args.video, False)
    else:
        with tempfile.TemporaryDirectory() as folder:
            video = Path(folder) / 'synthetic.mp4'
            synthetic_video(video)
            report = benchmark(video, True)
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
