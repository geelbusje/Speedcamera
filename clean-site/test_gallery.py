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

    def test_visual_ranking_uses_features_across_dates(self):
        names = [r[0] for r in self.writer.execute('SELECT name FROM photo ORDER BY name')]
        self.writer.execute('CREATE TABLE recognition(name TEXT PRIMARY KEY, features TEXT)')
        with self.writer:
            for name, features in zip(names, ('[[1,0],[0,1]]', '[[0,1],[1,0]]', '[[0.9,0.1],[0.1,0.9]]')):
                self.writer.execute('INSERT INTO recognition VALUES (?,?)', (name, features))
        result = self.gallery(similar=names[0])
        self.assertEqual(result['total'], 3)
        self.assertEqual([p['name'] for p in result['photos']], [names[0], names[2], names[1]])
        self.assertEqual(self.gallery(similar=names[0], min=40)['total'], 1)
        with self.assertRaises(ValueError):
            self.gallery(similar=names[3])

    def test_similarity_without_index_is_actionable(self):
        with self.assertRaisesRegex(ValueError, 'geïndexeerd'):
            self.gallery(similar='old.jpg')

    def test_combined_local_date_speed_and_direction(self):
        result = self.gallery(**{'from': '2026-12-29', 'to': '2026-12-29', 'min': 35, 'max': 45,
                                 'direction': 'A-B'})
        self.assertEqual(result['total'], 1)
        self.assertEqual(result['photos'][0]['time'], '29-12-2026 00:00:00')
        self.assertEqual(result['photos'][0]['speed'], 42)

    def test_search_is_literal_and_case_insensitive(self):
        self.assertEqual(self.gallery(q='AFFERDEN UIT')['total'], 2)
        self.assertEqual(self.gallery(q='29-12-2026 00:00')['total'], 1)
        self.assertEqual(self.gallery(q='%')['total'], 0)
        self.assertEqual(self.gallery(q="' OR 1=1 --")['total'], 0)
        self.assertEqual(self.gallery(direction='Onbekend')['total'], 1)

    def test_removed_attributes_do_not_filter_or_appear_in_results(self):
        result = self.gallery(vehicle='Personenauto', color='Rood')
        self.assertEqual(result['total'], 4)
        self.assertEqual(self.gallery(q='rood personenauto')['total'], 0)
        for photo in result['photos']:
            self.assertNotIn('vehicle', photo)
            self.assertNotIn('color', photo)

    def test_summer_time_day_boundary(self):
        self.add('20260701T215959', 40, 'Motorfiets', 'Zwart', 'B-A')
        self.add('20260701T220000', 50, 'Motorfiets', 'Zwart', 'B-A')
        self.assertEqual(self.gallery(**{'from': '2026-07-02', 'to': '2026-07-02'})['total'], 1)

    def test_pagination_and_new_measurements(self):
        for second in range(45):
            self.add(f'20261229T1100{second:02d}', 40, 'Motorfiets', 'Zwart', 'B-A')
        first = self.gallery(direction='B-A')
        second = self.gallery(page=1, direction='B-A')
        self.assertEqual(first['total'], 46)
        third = self.gallery(page=2, direction='B-A')
        self.assertEqual(len(first['photos']), 20)
        self.assertEqual(len(second['photos']), 20)
        self.assertEqual(len(third['photos']), 6)
        self.assertEqual(len({p['name'] for page in (first, second, third)
                              for p in page['photos']}), 46)
        self.add('20261229T120000', 40, 'Motorfiets', 'Zwart', 'B-A')
        self.assertEqual(self.gallery(direction='B-A')['total'], 47)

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
        third = self.gallery(sort='speed-desc', page=2)
        entries = first['photos'] + second['photos'] + third['photos']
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

    def minutes(self, hour, **filters):
        query = {"hour": [str(hour)], **{key: [str(value)] for key, value in filters.items()}}
        with closing(sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True)) as reader:
            return server.minute_passages(reader, query)['minutes']

    def test_actual_minute_counts_across_selected_calendar_days(self):
        self.add('20261228T230001', None, 'Motorfiets', 'Zwart', 'B-A')
        self.add('20261228T230101', 35, 'Motorfiets', 'Zwart', 'A-B')
        with self.writer:
            self.writer.execute("INSERT INTO measurement VALUES (?, ?, ?)",
                                ('20261229T235959000000Z-00000001.jpg', 45, None))
        rows = self.minutes(0)
        self.assertEqual(len(rows), 60)
        self.assertEqual(rows[0], ['00:00', [2, 1, 0]])
        self.assertEqual(rows[1], ['00:01', [1, 0, 0]])
        self.assertEqual(rows[2], ['00:02', [0, 0, 0]])
        self.assertEqual(rows[59], ['00:59', [0, 0, 1]])
        self.assertEqual(sum(sum(values) for _, values in rows),
                         sum(self.stats()['hourBlocks'][0][1]))
        selected = self.minutes(0, **{'from': '2026-12-29', 'to': '2026-12-29'})
        self.assertEqual(selected[0], ['00:00', [1, 1, 0]])
        self.assertEqual(selected[59], ['00:59', [0, 0, 0]])
        empty = self.minutes(0, **{'from': '2026-12-27', 'to': '2026-12-27'})
        self.assertTrue(all(values == [0, 0, 0] for _, values in empty))
        for invalid in (-1, 24, 'a', ''):
            with self.assertRaises(ValueError):
                self.minutes(invalid)

    def test_minute_counts_dst(self):
        self.add('20261025T003000', 35, 'Motorfiets', 'Zwart', 'A-B')
        self.add('20261025T013000', 36, 'Motorfiets', 'Zwart', 'B-A')
        autumn = self.minutes(2, **{'from': '2026-10-25', 'to': '2026-10-25'})
        self.assertEqual(autumn[30], ['02:30', [1, 1, 0]])
        self.add('20260329T013000', 35, 'Motorfiets', 'Zwart', 'A-B')
        spring = self.minutes(2, **{'from': '2026-03-29', 'to': '2026-03-29'})
        self.assertTrue(all(values == [0, 0, 0] for _, values in spring))
        self.assertEqual(self.minutes(3, **{'from': '2026-03-29', 'to': '2026-03-29'})[30],
                         ['03:30', [1, 0, 0]])

    def test_weekday_average_is_weighted_and_respects_period(self):
        # Local Mondays across different weeks; one without photo, one without speed.
        self.add('20261221T100000', 40, 'Motorfiets', 'Zwart', 'A-B')
        self.add('20261221T100001', 50, 'Motorfiets', 'Zwart', 'B-A')
        self.add('20261221T100002', None, 'Motorfiets', 'Zwart', None)
        with self.writer:
            self.writer.execute("INSERT INTO measurement VALUES (?, ?, ?)",
                                ('20261221T100003000000Z-00000001.jpg', 45, 'A-B'))
        by_day = self.stats()['weekdaySpeeds']
        self.assertEqual([row['day'] for row in by_day],
                         ['Maandag', 'Dinsdag', 'Woensdag', 'Donderdag', 'Vrijdag', 'Zaterdag', 'Zondag'])
        self.assertEqual(by_day[0]['all'], {'count': 4, 'average': 42.0})
        self.assertEqual(by_day[1]['all'], {'count': 2, 'average': 35.0})
        self.assertEqual(by_day[6]['all'], {'count': 0, 'average': None})
        selected = self.stats(**{'from': '2026-12-21', 'to': '2026-12-21'})
        self.assertEqual(selected['weekdaySpeeds'][0]['all'], {'count': 3, 'average': 45.0})
        self.assertEqual(selected['weekdaySpeeds'][1]['all'], {'count': 0, 'average': None})

    def test_speed_distribution_every_integer_and_outliers(self):
        speeds = [20, 29, *range(30, 66), 66, 90, None, 35.6, 65.4]
        for second, speed in enumerate(speeds):
            self.add(f'20261231T1000{second:02d}', speed, 'Motorfiets', 'Zwart', 'A-B')
        self.add('20261231T110000', 30, 'Motorfiets', 'Zwart', 'B-A')
        self.add('20261231T110001', 65, 'Motorfiets', 'Zwart', None)
        stats = self.stats(**{'from': '2026-12-31', 'to': '2026-12-31'})
        bands = dict(stats['speedBands'])
        self.assertEqual(list(bands), ['< 30', *map(str, range(30, 66)), '> 65'])
        self.assertEqual(bands['< 30'], [2, 0, 0])
        self.assertEqual(bands['> 65'], [2, 0, 0])
        self.assertEqual(bands['30'], [1, 1, 0])
        self.assertEqual(bands['35'], [1, 0, 0])
        self.assertEqual(bands['36'], [2, 0, 0])
        self.assertEqual(bands['65'], [2, 0, 1])
        self.assertEqual(sum(sum(row) for row in bands.values()), stats['measured'])
        self.assertEqual(stats['bands'][2], 35)  # strict >35, not rounded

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
        self.assertEqual(stats['weekdaySpeeds'][6]['all'], {'count': 2, 'average': 35.5})
        self.assertEqual(stats['bands'], [0, 1, 1])
        empty = self.stats(**{'from': '2026-01-01', 'to': '2026-01-01'})
        self.assertEqual(empty['total'], 0)
        self.assertIsNone(empty['average'])
        self.assertEqual(len(empty['hourBlocks']), 24)
        self.assertEqual(len(empty['weekdays']), 7)
        self.assertTrue(all(row['all'] == {'count': 0, 'average': None} for row in empty['weekdaySpeeds']))
        self.assertEqual(len(empty['speedBands']), 38)
        self.assertTrue(all(counts == [0, 0, 0] for _, counts in empty['speedBands']))

    def timeline(self, **filters):
        with closing(sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True)) as reader:
            return server.speed_timeline(reader, {key: [str(value)] for key, value in filters.items()})

    def test_weekday_filter_and_search_use_dutch_dates(self):
        self.assertEqual(self.gallery(weekday='Dinsdag')['total'], 2)
        self.assertEqual(self.gallery(q='dinsdag')['total'], 2)
        self.assertEqual(self.gallery(weekday='Maandag')['total'], 1)
        self.assertEqual(self.gallery(weekday='Dinsdag', direction='A-B')['total'], 1)
        self.assertEqual(self.gallery(weekday='Dinsdag', **{'from':'2026-12-30','to':'2026-12-30'})['total'], 0)
        self.add('20260701T220000', 18, 'Motorfiets', 'Zwart', 'B-A')
        self.assertEqual(self.gallery(weekday='Donderdag')['total'], 1)
        with self.assertRaises(ValueError):
            self.gallery(weekday='not-a-day')

    def test_timeline_default_and_navigation(self):
        all_data = self.timeline()
        self.assertEqual((all_data['from'], all_data['to']), ('2026-12-28', '2026-12-30'))
        self.assertEqual(sum(p['count'] for p in all_data['points']), 4)
        timeline = self.timeline(anchor='2026-12-30')
        self.assertEqual((timeline['from'], timeline['to']), ('2026-12-30','2026-12-30'))
        self.assertEqual(len(timeline['points']), 24)
        self.assertEqual(timeline['points'][0]['average'], 51)
        self.assertIsNone(timeline['points'][1]['average'])
        previous = self.timeline(**timeline['previous'])
        self.assertEqual(previous['from'], '2026-12-29')
        self.assertEqual(previous['points'][0]['average'], 42)
        self.assertEqual(previous['points'][11]['average'], 28)
        self.assertEqual(previous['points'][0]['count'], 1)
        self.assertEqual(self.timeline(**previous['next'])['from'], '2026-12-30')

    def test_timeline_bucket_means_direction_and_nulls(self):
        self.add('20261229T100001', 70, 'Motorfiets', 'Zwart', 'B-A')
        self.add('20261229T100002', None, 'Motorfiets', 'Zwart', 'B-A')
        self.writer.execute("INSERT INTO measurement VALUES ('20261229T100003000000Z-00000001.jpg', 10, 'A-B')")
        self.writer.commit()
        filters = {'from':'2026-12-29', 'to':'2026-12-29'}
        points = self.timeline(unit='hour', **filters)['points']
        self.assertEqual(points[11]['count'], 3)
        self.assertEqual(points[11]['average'], 36)
        for unit in ('day','week','month','year'):
            entry = self.timeline(unit=unit, **filters)['points'][0]
            self.assertEqual(entry['count'], 4)
            self.assertEqual(entry['average'], 37.5)
            entry = self.timeline(unit=unit, direction='in', **filters)['points'][0]
            self.assertEqual(entry['count'], 2)
            self.assertEqual(entry['average'], 49)
        self.assertEqual(self.timeline(unit='day', direction='out', **filters)['points'][0]['average'], 26)

    def test_timeline_iso_weeks_months_and_calendar_years(self):
        self.add('20261231T230000', 80, 'Motorfiets', 'Zwart', 'B-A') # Jan 1 local
        self.add('20270103T230000', 60, 'Motorfiets', 'Zwart', 'B-A') # Monday Jan 4
        filters = {'from':'2026-12-28', 'to':'2027-01-05'}
        week = self.timeline(unit='week', **filters)['points']
        self.assertEqual([p['label'] for p in week], ['W53 · 2026', 'W01 · 2027'])
        self.assertEqual([p['count'] for p in week], [5,1])
        self.assertEqual(week[1]['average'], 60)
        month = self.timeline(unit='month', **filters)['points']
        self.assertEqual([p['label'] for p in month], ['12/2026','01/2027'])
        year = self.timeline(unit='year', **filters)['points']
        self.assertEqual([p['label'] for p in year], ['2026','2027'])
        self.assertEqual(year[1]['average'], 70)
        custom = self.timeline(unit='day', **filters)
        self.assertEqual(custom['next'], {'from':'2027-01-06','to':'2027-01-14'})
        self.assertEqual(custom['previous'], {'from':'2026-12-19','to':'2026-12-27'})

    def test_timeline_dst_hours_are_chronological(self):
        self.add('20261025T003000', 20, 'Motorfiets', 'Zwart', 'A-B')
        self.add('20261025T013000', 40, 'Motorfiets', 'Zwart', 'B-A')
        autumn = self.timeline(anchor='2026-10-25')['points']
        self.assertEqual(len(autumn), 25)
        self.assertEqual([p['average'] for p in autumn if p['label'] == '02:00'], [20,40])
        self.assertNotEqual(autumn[2]['detail'], autumn[3]['detail'])
        spring = self.timeline(anchor='2026-03-29')['points']
        self.assertEqual(len(spring), 23)
        self.assertNotIn('02:00', [p['label'] for p in spring])

    def test_timeline_invalid_and_large_requests(self):
        for filters in ({'unit':'minute'}, {'direction':'unknown'}, {'anchor':'garbage'},
                        {'from':'2026-12-30','to':'2026-12-29'}):
            with self.assertRaises(ValueError):
                self.timeline(**filters)

    def test_timeline_long_period_keeps_all_data(self):
        self.add('20260101T100000', 70, 'Motorfiets', 'Zwart', 'A-B')
        result = self.timeline()
        self.assertEqual(result['from'], '2026-01-01')
        self.assertEqual(result['to'], '2026-12-30')
        self.assertLessEqual(len(result['points']), server.TIMELINE_MAX_POINTS)
        self.assertEqual(sum(p['count'] for p in result['points']), 5)
        self.assertEqual(sum(p['count'] for p in self.timeline(**{'from':'2026-12-29'})['points']), 3)
        self.assertEqual(sum(p['count'] for p in self.timeline(**{'to':'2026-12-28'})['points']), 2)

    def test_invalid_ranges(self):
        for filters in ({'min': 55, 'max': 20}, {'min': 'nan'}, {'from': '2026-12-30', 'to': '2026-12-29'}):
            with self.assertRaises(ValueError):
                self.gallery(**filters)


if __name__ == '__main__':
    unittest.main()

