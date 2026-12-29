"""Read-only comparison of video filename times and stored import start times."""
import argparse
import hashlib
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo


def filename_time(path):
    match = re.search(r'(?<!\d)(\d{8})[T_ -]?(\d{6})(Z)?(?!\d)', path.stem, re.I)
    if not match:
        return None
    try:
        stamp = datetime.strptime(match[1] + match[2], '%Y%m%d%H%M%S')
        zone = timezone.utc if match[3] else ZoneInfo('Europe/Amsterdam')
        return stamp.replace(tzinfo=zone).astimezone(timezone.utc)
    except ValueError:
        return None


def file_hash(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def source_key(digest, channel, start):
    return hashlib.sha256(f'{digest}|{channel}|{start.isoformat()}'.encode()).hexdigest()


def inspect(database, folder):
    uri = database.resolve().as_uri() + '?mode=ro'
    with sqlite3.connect(uri, uri=True) as db:
        sources = db.execute('SELECT source, channel, start FROM video_source').fetchall()
        counts = dict(db.execute('SELECT source, count(*) FROM video_passage GROUP BY source'))
    by_key = {source: (channel, datetime.fromisoformat(start)) for source, channel, start in sources}
    for path in folder.rglob('*'):
        if not path.is_file() or path.suffix.lower() not in {'.mp4', '.mkv', '.avi', '.mov', '.ts', '.m4v'}:
            continue
        desired = filename_time(path)
        if desired is None:
            print(f'{path.name}: geen herkenbare tijd in bestandsnaam')
            continue
        digest = file_hash(path)
        # Older automatic imports used the filesystem modification time.
        candidates = [datetime.fromtimestamp(path.stat().st_mtime, timezone.utc), desired]
        found = False
        for channel in {entry[0] for entry in by_key.values()}:
            for candidate in candidates:
                key = source_key(digest, channel, candidate)
                if key not in by_key:
                    continue
                stored = by_key[key][1]
                delta = (desired - stored).total_seconds()
                print(f'{path.name}: correctie {delta:+.0f} s, {counts.get(key, 0)} gekoppelde passages')
                found = True
                break
            if found:
                break
        if not found:
            print(f'{path.name}: geen eenduidige koppeling; overgeslagen')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('database', type=Path)
    parser.add_argument('folder', type=Path)
    args = parser.parse_args()
    inspect(args.database, args.folder)
