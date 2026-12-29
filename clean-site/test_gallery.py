"""Regression tests for the website's read-only gallery filters."""
import importlib.util
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

spec = importlib.util.spec_from_file_location('gallery_server', Path(__file__).with_name('server.py'))
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)


class GalleryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'measurements.sqlite'
        self.writer = sqlite3.connect(self.path)
        self.addCleanup(self.writer.close)
        self.writer.executescript('''PRAGMA journal_mode=WAL;
            CREATE TABLE photo(name TEXT PRIMARY KEY, speed INTEGER, vehicle TEXT, color TEXT);
            CREATE TABLE measurement(name TEXT PRIMARY KEY, speed INTEGER, direction TEXT);''')
        self.add('20261228T230000', 42, 'Personenauto', 'Rood', 'A-B')
        self.add('20261229T100000', 28, 'Motorfiets', 'Zwart', 'B-A')
        self.add('20261229T230000', 51, 'Bestelauto', 'Wit', 'A-B')
        self.add('20261228T225959', 33, 'Personenauto', 'Rood', None)

    def add(self, stamp, speed, vehicle, color, direction):
        name = f'{stamp}000000Z-00000001.jpg'
        with self.writer:
            self.writer.execute('INSERT INTO photo VALUES (?, ?, ?, ?)', (name, speed, vehicle, color))
            self.writer.execute('INSERT INTO measurement VALUES (?, ?, ?)', (name, speed, direction))

    def gallery(self, page=0, **filters):
        with closing(sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True)) as reader:
            return server.gallery_page(reader, {key: [str(value)] for key, value in filters.items()}, page)

    def test_combined_local_date_speed_direction_type_and_color(self):
        result = self.gallery(**{'from': '2026-12-29', 'to': '2026-12-29', 'min': 35, 'max': 45,
                                 'direction': 'A-B', 'vehicle': 'Personenauto', 'color': 'Rood'})
        self.assertEqual(result['total'], 1)
        self.assertEqual(result['photos'][0]['time'], '29-12-2026 00:00:00')
        self.assertEqual(result['photos'][0]['speed'], 42)

    def test_search_is_literal_and_case_insensitive(self):
        self.assertEqual(self.gallery(q='ROOD personenauto')['total'], 2)
        self.assertEqual(self.gallery(q='29-12-2026 00:00')['total'], 1)
        self.assertEqual(self.gallery(q='%')['total'], 0)
        self.assertEqual(self.gallery(q="' OR 1=1 --")['total'], 0)
        self.assertEqual(self.gallery(direction='Onbekend')['total'], 1)

    def test_summer_time_day_boundary(self):
        self.add('20260701T215959', 40, 'Motorfiets', 'Zwart', 'B-A')
        self.add('20260701T220000', 50, 'Motorfiets', 'Zwart', 'B-A')
        self.assertEqual(self.gallery(**{'from': '2026-07-02', 'to': '2026-07-02'})['total'], 1)

    def test_pagination_and_new_measurements(self):
        for second in range(45):
            self.add(f'20261229T1100{second:02d}', 40, 'Motorfiets', 'Zwart', 'B-A')
        first = self.gallery(q='motorfiets')
        second = self.gallery(page=1, q='motorfiets')
        self.assertEqual(first['total'], 46)
        self.assertEqual(len(first['photos']), 40)
        self.assertEqual(len(second['photos']), 6)
        self.assertFalse({p['name'] for p in first['photos']} & {p['name'] for p in second['photos']})
        self.add('20261229T120000', 40, 'Motorfiets', 'Zwart', 'B-A')
        self.assertEqual(self.gallery(q='motorfiets')['total'], 47)

    def test_invalid_ranges(self):
        for filters in ({'min': 55, 'max': 20}, {'min': 'nan'}, {'from': '2026-12-30', 'to': '2026-12-29'}):
            with self.assertRaises(ValueError):
                self.gallery(**filters)


if __name__ == '__main__':
    unittest.main()
