"""Removing photo attributes must preserve speed images and person filtering."""
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

import nas


class PhotoLabelsDisabled(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.photos = self.root / 'fotos'
        self.photos.mkdir()
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.executescript('''CREATE TABLE photo(name TEXT PRIMARY KEY, size, speed, color, vehicle);
            CREATE TABLE recognition(name TEXT PRIMARY KEY, features, color, vehicle);''')
        self.db.execute("INSERT INTO recognition VALUES ('existing', '[[0],[0]]', 'Groen', 'Tractor')")
        self.db.commit()
        self.guard = Mock(photo_contains_person=Mock(return_value=False))
        pixels = Image.new('RGB', (1280, 960), '#bb1818')
        self.frame = SimpleNamespace(to_image=lambda: pixels.copy(),
            reformat=lambda **kwargs: SimpleNamespace(to_image=lambda: pixels.resize((800, 600))))
        self.config = {'points': [[100, 320], [350, 320]], 'meters': 11.6}
        self.now = datetime(2026, 12, 31, 12, tzinfo=timezone.utc)
        globals_patch = patch.multiple(nas, create=True, ROOT=self.root, photos=self.photos, archive=self.db,
            recognition=self.guard, Image=Image, ImageDraw=ImageDraw, ImageFilter=ImageFilter,
            ImageFont=ImageFont, ImageOps=ImageOps)
        globals_patch.start()
        self.addCleanup(globals_patch.stop)

    def save(self, name, dark=False):
        return nas.save_photo((.9, self.frame, 7, (50, 200, 400, 400), dark), self.config,
                              (1., 'A-B'), 1, self.now, name, 42)

    def test_default_stores_features_without_classifying_labels(self):
        self.assertFalse(nas.PHOTO_LABELS_ENABLED)
        statements = []
        self.db.set_trace_callback(statements.append)
        with patch.object(nas, 'classify_vehicle', side_effect=AssertionError('attributes disabled')):
            self.assertEqual(self.save('disabled.jpg'), 'saved')
        self.db.set_trace_callback(None)
        self.assertFalse(any('SELECT features' in sql for sql in statements))
        self.assertEqual(self.db.execute('SELECT count(*) FROM recognition').fetchone()[0], 2)
        row = self.db.execute('SELECT speed,color,vehicle FROM photo').fetchone()
        self.assertEqual(tuple(row), (42, 'Onbekend', 'Onbekend'))
        self.assertEqual(tuple(self.db.execute('SELECT color,vehicle FROM recognition').fetchone()), ('Groen', 'Tractor'))
        self.guard.photo_contains_person.assert_called_once()

    def test_same_speed_photo_bytes_with_and_without_attributes(self):
        with patch.object(nas, 'PHOTO_LABELS_ENABLED', True), \
             patch.object(nas, 'classify_vehicle', return_value=('Rood', 'Personenauto')):
            self.assertEqual(self.save('before.jpg'), 'saved')
        self.assertEqual(self.save('after.jpg'), 'saved')
        self.assertEqual((self.photos / 'before.jpg').read_bytes(), (self.photos / 'after.jpg').read_bytes())
        before, after = self.db.execute('SELECT size,speed FROM photo ORDER BY name DESC').fetchall()
        self.assertEqual(tuple(before), tuple(after))
        self.assertEqual(self.db.execute('SELECT count(*) FROM recognition').fetchone()[0], 3)

    def test_backfill_existing_photos_is_resumable_and_preserves_originals(self):
        names = ['20261229T100000000000Z-00000001.jpg', '20261229T110000000000Z-00000002.jpg']
        self.db.execute('CREATE TABLE measurement(name TEXT PRIMARY KEY, channel INTEGER)')
        for name in names:
            self.frame.to_image().save(self.photos / name)
            self.db.execute('INSERT INTO photo VALUES (?,100,42,?,?)', (name, 'Onbekend', 'Onbekend'))
        self.db.commit()
        original = {name: (self.photos / name).read_bytes() for name in names}
        self.guard.detect.return_value = (7, Image.new('RGB', (100, 50), 'red'))
        with patch.object(nas, 'load_json', return_value={'1': self.config}):
            self.assertTrue(nas.backfill_archive_photo(1))
            self.assertTrue(nas.backfill_archive_photo(1))
            self.assertFalse(nas.backfill_archive_photo(1))
        self.assertEqual(self.guard.detect.call_count, 2)
        self.assertEqual(self.db.execute('SELECT count(*) FROM similarity_archive').fetchone()[0], 2)
        for name in names:
            self.assertEqual((self.photos / name).read_bytes(), original[name])
            self.assertIsNotNone(self.db.execute('SELECT features FROM recognition WHERE name=?', (name,)).fetchone())
        self.assertEqual(self.db.execute('SELECT count(*) FROM measurement').fetchone()[0], 0)

    def test_backfill_skips_ambiguous_and_missing_photos_without_retry_loop(self):
        self.db.execute('CREATE TABLE measurement(name TEXT PRIMARY KEY, channel INTEGER)')
        name = '20261229T100000000000Z-00000001.jpg'
        self.db.execute('INSERT INTO photo VALUES (?,100,42,?,?)', (name, 'Onbekend', 'Onbekend'))
        self.db.commit()
        with patch.object(nas, 'load_json', return_value={'1': self.config}):
            self.assertTrue(nas.backfill_archive_photo(1))
            self.assertFalse(nas.backfill_archive_photo(1))
        self.assertEqual(self.db.execute('SELECT status FROM similarity_archive').fetchone()[0], 'unreadable')
        self.guard.detect.assert_not_called()

    def test_backfill_does_not_index_ambiguous_detection(self):
        self.db.execute('CREATE TABLE measurement(name TEXT PRIMARY KEY, channel INTEGER)')
        name = '20261229T100000000000Z-00000001.jpg'
        self.frame.to_image().save(self.photos / name)
        self.db.execute('INSERT INTO photo VALUES (?,100,42,?,?)', (name, 'Onbekend', 'Onbekend'))
        self.db.commit()
        self.guard.detect.return_value = None
        with patch.object(nas, 'load_json', return_value={'1': self.config}):
            self.assertTrue(nas.backfill_archive_photo(1))
            self.assertFalse(nas.backfill_archive_photo(1))
        self.assertIsNone(self.db.execute('SELECT features FROM recognition WHERE name=?', (name,)).fetchone())
        self.assertEqual(self.db.execute('SELECT status FROM similarity_archive').fetchone()[0], 'no-unambiguous-vehicle')

    def test_person_guard_still_suppresses_photo(self):
        self.guard.photo_contains_person.return_value = True
        self.assertEqual(self.save('person.jpg'), 'person')
        self.assertFalse((self.photos / 'person.jpg').exists())
        self.assertEqual(self.db.execute('SELECT count(*) FROM photo').fetchone()[0], 0)

    def test_dark_photo_is_saved_without_attributes(self):
        self.assertEqual(self.save('dark.jpg', dark=True), 'saved_dark')
        self.assertEqual(tuple(self.db.execute('SELECT speed,color,vehicle FROM photo').fetchone()),
                         (42, 'Onbekend', 'Onbekend'))


if __name__ == '__main__':
    unittest.main()
