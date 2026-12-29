"""Rebuild measurements in a NEW directory using the current calibration.

Run on the QNAP with the same Python environment as nas.py. Existing data and
original videos are never deleted or modified. Review the output before switching.
"""
import argparse
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

from inspect_video_times import filename_time, file_hash, source_key


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', required=True, type=Path, help='Current data directory')
    parser.add_argument('--videos', required=True, type=Path, help='Original video directory')
    parser.add_argument('--output', required=True, type=Path, help='New, nonexistent directory')
    parser.add_argument('--channel', type=int, default=1)
    args = parser.parse_args()
    data, videos, output = (p.resolve() for p in (args.data, args.videos, args.output))
    if not videos.is_dir() or not (data / 'metingen.json').is_file():
        parser.error('Videomap of huidige kalibratie ontbreekt.')
    if output.exists() or output == videos or videos in output.parents or output == data:
        parser.error('Uitvoer moet een nieuwe map buiten de videomap zijn.')
    files = sorted(p for p in videos.rglob('*') if p.is_file() and
                   p.suffix.lower() in {'.mp4', '.mkv', '.avi', '.mov', '.ts', '.m4v'})
    if not files:
        parser.error('Geen video’s gevonden.')
    starts = [filename_time(p) for p in files]
    if any(start is None for start in starts):
        parser.error('Een of meer bestandsnamen bevatten geen herkenbare tijd. Niets gewijzigd.')
    os.environ['DATA_DIR'] = str(output)
    os.environ['MODEL_DIR'] = str(data / 'model')
    os.environ['OFFLINE'] = '1'
    import nas
    import av
    from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageOps
    from offline_video import VideoImport
    config = nas.calibration(json.loads((data / 'metingen.json').read_text(encoding='utf-8'))[str(args.channel)])
    output.mkdir(parents=True)
    shutil.copy2(data / 'metingen.json', output / 'metingen.json')
    nas.av, nas.Image, nas.ImageDraw, nas.ImageFont = av, Image, ImageDraw, ImageFont
    nas.ImageFilter, nas.ImageOps = ImageFilter, ImageOps
    nas.recognition = nas.VehicleRecognition()
    nas.photos = output / 'fotos'
    nas.photos.mkdir()
    nas.archive = nas.open_archive()
    job = VideoImport(sys.modules['nas'])
    failed = []
    try:
        for path, start in zip(files, starts):
            try:
                source = source_key(file_hash(path), args.channel, start)
                with nas.archive:
                    nas.archive.execute('INSERT INTO video_source VALUES (?,?,?,?)',
                        (source, json.dumps(config, sort_keys=True), args.channel, start.isoformat()))
                job.update(state='processing', added=0, matched=0, repeated=0, photos=0, without_photo=0)
                job.process(path, source, (config, args.channel, start, False), False)
                status = job.status()
                if status['state'] != 'done':
                    raise RuntimeError(status.get('error', status['state']))
                print(f"{path.name}: {status['added']} metingen", flush=True)
            except Exception as error:
                failed.append(path.name)
                print(f'{path.name}: MISLUKT: {error}', flush=True)
    finally:
        nas.archive.close()
    (output / 'rebuild-result.json').write_text(json.dumps({
        'videos': len(files), 'failed': failed
    }), encoding='utf-8')
    print(f'Uitvoer: {output}; fouten: {len(failed)}', flush=True)
    return bool(failed)


if __name__ == '__main__':
    sys.exit(main())
