"""Replace the measurement database and photos after an offline rebuild.

Stop both website and scanner containers before running. Original videos and
calibration are not touched. The old database and photos are deleted after a
successful replacement.
"""
import argparse
import json
import os
import shutil
import sqlite3
import tempfile
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', required=True, type=Path)
    parser.add_argument('--rebuilt', required=True, type=Path)
    parser.add_argument('--services-stopped', action='store_true',
                        help='Both website and scanner are stopped')
    args = parser.parse_args()
    if not args.services_stopped:
        parser.error('Stop eerst de website en videoscanner.')
    data, rebuilt = args.data.resolve(), args.rebuilt.resolve()
    if not data.is_dir() or not rebuilt.is_dir() or data == rebuilt or rebuilt in data.parents:
        parser.error('Ongeldige mappen.')
    names = ('foto-index.sqlite', 'fotos')
    for root in (data, rebuilt):
        if any((root / ('foto-index.sqlite' + suffix)).exists() for suffix in ('-wal', '-shm', '-journal')):
            parser.error('SQLite-journal aanwezig. Stop alle processen en sluit de database af.')
    if not (rebuilt / names[0]).is_file() or not (rebuilt / names[1]).is_dir():
        parser.error('Nieuwe database of fotomap ontbreekt.')
    try:
        result = json.loads((rebuilt / 'rebuild-result.json').read_text(encoding='utf-8'))
        if result['videos'] < 1 or result['failed']:
            raise ValueError('Niet alle video’s zijn verwerkt.')
    except (OSError, ValueError, KeyError) as error:
        parser.error(f'Herverwerking niet voltooid: {error}')
    if any((root / name).is_symlink() for root in (data, rebuilt) for name in names):
        parser.error('Symbolische koppelingen worden niet ondersteund.')
    with sqlite3.connect((rebuilt / names[0]).as_uri() + '?mode=ro', uri=True) as db:
        if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            parser.error('Nieuwe database is beschadigd.')
        count = db.execute('SELECT count(*) FROM measurement').fetchone()[0]
        if not count:
            parser.error('Geen nieuwe metingen gevonden. Oude gegevens blijven behouden.')
        missing = [row[0] for row in db.execute('SELECT name FROM photo')
                   if not (rebuilt / 'fotos' / row[0]).is_file()]
        if missing:
            parser.error('Nieuwe database verwijst naar ontbrekende foto’s.')
    db.close()
    # Keep old files in a private directory until all moves succeed.
    backup = Path(tempfile.mkdtemp(prefix='.previous-measurements-', dir=data))
    moves = []
    try:
        for name in names:
            if (data / name).exists():
                os.replace(data / name, backup / name)
                moves.append((backup / name, data / name))
        for name in names:
            os.replace(rebuilt / name, data / name)
            moves.append((data / name, rebuilt / name))
    except OSError:
        for source, target in reversed(moves):
            os.replace(source, target)
        backup.rmdir()
        raise
    shutil.rmtree(backup)
    print(f'Nieuwe database actief: {count} metingen. Oude metingen en foto’s verwijderd.')


if __name__ == '__main__':
    main()
