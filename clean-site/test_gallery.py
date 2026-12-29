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

    def test_direction_labels_search_and_sort(self):
        self.assertEqual(self.gallery(q='Afferden uit')['total'], 2)
        self.assertEqual(self.gallery(direction='Afferden in')['total'], 1)
        self.assertEqual(self.gallery(direction='A-B')['photos'][0]['directionLabel'], 'Afferden uit')
        for sort, expected in (
                ('speed-desc', [51, 42, 33, 28]), ('speed-asc', [28, 33, 42, 51]),
                ('direction-out', [51, 42, 28, 33]), ('direction-in', [28, 51, 42, 33]),
                ('oldest', [33, 42, 28, 51])):
            self.assertEqual([p['speed'] for p in self.gallery(sort=sort)['photos']], expected)
        # Photos without a measurement still sort on the photo speed;
        # unknown speed and direction are always placed last in those sorts.
        self.writer.execute("INSERT INTO photo VALUES (?, NULL, 'Onbekend', 'Onbekend')",
                            ('20261229T125000000000Z-00000001.jpg',))
        self.writer.commit()
        self.assertIsNone(self.gallery(sort='speed-asc')['photos'][-1]['speed'])
        self.assertEqual(self.gallery(sort='direction-in')['photos'][-1]['directionLabel'], 'Onbekend')
        with self.assertRaises(ValueError):
            self.gallery(sort='speed; DROP TABLE photo')

    def test_sorted_pagination(self):
        for second in range(45):
            self.add(f'20261229T1100{second:02d}', 40 + second, 'Motorfiets', 'Zwart', 'B-A')
        first = self.gallery(sort='speed-desc', page=0)
        second = self.gallery(sort='speed-desc', page=1)
        entries = first['photos'] + second['photos']
        self.assertEqual(len({entry['name'] for entry in entries}), 49)
        self.assertEqual([entry['speed'] for entry in entries], sorted(
            [entry['speed'] for entry in entries], reverse=True))

    def stats(self, **filters):
        with closing(sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True)) as reader:
            return server.traffic_statistics(reader, {key: [str(value)] for key, value in filters.items()})

    def test_statistics_all_measurements_including_without_photo(self):
        self.writer.execute('INSERT INTO measurement VALUES (?, ?, ?)',
                            ('20261229T100001000000Z-00000001.jpg', 22, 'B-A'))
        self.writer.commit()
        stats = self.stats()
        self.assertEqual(stats['total'], 5)
        self.assertEqual(stats['measured'], 5)
        self.assertEqual(stats['directions'], [['Afferden uit', 2], ['Afferden in', 2], ['Onbekend', 1]])
        self.assertEqual(stats['directionSpeeds'], [['Afferden uit', 46.5], ['Afferden in', 25.0], ['Onbekend', 33.0]])
        self.assertEqual(stats['bands'], [1, 2, 2])
        self.assertEqual(stats['hourBlocks'][0][1], [2, 0, 0])
        self.assertEqual(stats['hourBlocks'][11][1], [0, 2, 0])
        self.assertEqual(stats['weekdays'][0][1], [0, 0, 1])  # Monday
        self.assertEqual(stats['weekdays'][1][1], [1, 2, 0])  # Tuesday
        self.assertEqual(stats['weekdays'][2][1], [1, 0, 0])  # Wednesday
        self.assertEqual(sum(sum(row[1]) for row in stats['speedBands']), 5)
        self.assertEqual(self.stats(**{'from': '2026-12-29', 'to': '2026-12-29'})['total'], 3)

    def test_hourly_average_weighted_and_direction_filtered(self):
        # Local hour 00 spans multiple dates. Null speeds must not count in the average.
        self.add('20261230T230000', 27, 'Motorfiets', 'Zwart', 'B-A')
        self.add('20261230T230001', None, 'Motorfiets', 'Zwart', 'B-A')
        self.add('20261230T230002', 60, 'Motorfiets', 'Zwart', 'B-A')
        rows = self.stats()['hourSpeeds']
        self.assertEqual(len(rows), 24)
        self.assertEqual(rows[0]['all'], {'count': 4, 'average': 45.0})
        self.assertEqual(rows[0]['out'], {'count': 2, 'average': 46.5})
        self.assertEqual(rows[0]['in'], {'count': 2, 'average': 43.5})
        self.assertEqual(rows[1]['all'], {'count': 0, 'average': None})
        self.assertEqual(rows[11]['all'], {'count': 1, 'average': 28.0})
        selected = self.stats(**{'from': '2026-12-29', 'to': '2026-12-29'})
        self.assertEqual(selected['hourSpeeds'][0]['all'], {'count': 1, 'average': 42.0})

    def test_measurement_summary_includes_without_photos(self):
        with self.writer:
            self.writer.execute("INSERT INTO measurement VALUES ('no-photo', 46, 'B-A')")
            self.writer.execute("INSERT INTO measurement VALUES ('no-speed', NULL, 'B-A')")
        with closing(sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True)) as reader:
            summary = server.measurement_summary(reader)
        self.assertEqual(summary, {'count': 6, 'average': 40.0})
        with closing(sqlite3.connect(':memory:')) as reader:
            reader.execute("CREATE TABLE measurement(speed INTEGER)")
            self.assertEqual(server.measurement_summary(reader), {'count': 0, 'average': None})

    def test_statistics_dst_and_empty_period(self):
        self.add('20261025T003000', 35, 'Motorfiets', 'Zwart', 'A-B')
        self.add('20261025T013000', 36, 'Motorfiets', 'Zwart', 'B-A')
        stats = self.stats(**{'from': '2026-10-25', 'to': '2026-10-25'})
        self.assertEqual(stats['hourSpeeds'][2]['all'], {'count': 2, 'average': 35.5})
        self.assertEqual(stats['hourBlocks'][2][1], [1, 1, 0])  # local 02:30 occurs twice
        self.assertEqual(stats['weekdays'][6][1], [1, 1, 0])
        self.assertEqual(stats['bands'], [0, 1, 1])
        empty = self.stats(**{'from': '2026-01-01', 'to': '2026-01-01'})
        self.assertEqual(empty['total'], 0)
        self.assertIsNone(empty['average'])
        self.assertEqual(len(empty['hourBlocks']), 24)
        self.assertEqual(len(empty['weekdays']), 7)

    def test_invalid_ranges(self):
        for filters in ({'min': 55, 'max': 20}, {'min': 'nan'}, {'from': '2026-12-30', 'to': '2026-12-29'}):
            with self.assertRaises(ValueError):
                self.gallery(**filters)


if __name__ == '__main__':
    unittest.main()

