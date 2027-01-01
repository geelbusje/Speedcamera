"""Day findings, completion gating and historical corrections."""
import importlib.util
import sqlite3
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from datetime import datetime
from zoneinfo import ZoneInfo

spec = importlib.util.spec_from_file_location('report_server', Path(__file__).with_name('server.py'))
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)


class DailyReportTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.execute('CREATE TABLE measurement(name TEXT, speed REAL, direction TEXT)')
        self.db.executemany('INSERT INTO measurement VALUES (?, ?, ?)', [
            ('20261228T230000', 30, 'A-B'),
            ('20261229T100000', 42, 'A-B'),
            ('20261229T100100', None, 'B-A'),
            ('20261229T230000', 25, 'B-A')])
        self.queue = {'pending': 0, 'pendingDays': [], 'updated': time.time()}
        self.patcher = patch.object(server, 'video_queue', self.queue)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def reports(self, **query):
        return server.traffic_statistics(self.db, {key: [value] for key, value in query.items()})['dailyReports']['reports']

    def test_historical_days_local_midnight_and_actual_findings(self):
        reports = self.reports()
        self.assertEqual([r['date'] for r in reports], ['2026-12-30', '2026-12-29'])
        text = ' '.join(reports[1]['paragraphs'])
        self.assertIn('3 passages', text)
        self.assertIn('1 van de 2 snelheidsmetingen (50.0%)', text)
        self.assertIn('36.0 km/u', text)
        self.assertIn('11:00–11:59 met 2 passages', text)
        self.assertIn('Voor 1 passages ontbreekt', text)
        self.assertIn('Geen van de 1', ' '.join(reports[0]['paragraphs']))

    def test_pending_day_and_unknown_or_stale_queue(self):
        self.queue.update(pending=1, pendingDays=['2026-12-30'])
        self.assertEqual([r['date'] for r in self.reports()], ['2026-12-29'])
        self.queue['pending'] = None
        self.assertEqual(self.reports(), [])
        self.queue.update(pending=0, updated=time.time() - 181)
        self.assertEqual(self.reports(), [])

    def test_period_and_backdated_corrections(self):
        reports = self.reports(**{'from': '2026-12-29', 'to': '2026-12-29'})
        self.assertEqual(len(reports), 1)
        self.db.execute("UPDATE measurement SET speed=28 WHERE speed=42")
        self.assertIn('Geen van de 2', ' '.join(self.reports()[1]['paragraphs']))

    def test_current_day_never_published(self):
        day = datetime(2026, 12, 29, 23, tzinfo=ZoneInfo('Europe/Amsterdam'))
        self.assertEqual(server.daily_reports({day.date(): {}}, now=day)['reports'], [])

    def test_pending_files_use_amsterdam_date_and_cross_midnight_guard(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            database = folder / 'db.sqlite'
            with sqlite3.connect(database) as db:
                db.executescript('CREATE TABLE video_file(path,channel,size,mtime_ns,source); CREATE TABLE video_source(source);')
            (folder / '20261228T233000Z.mp4').write_bytes(b'video')
            days = set()
            self.assertEqual(server.count_pending_videos(folder, database, pending_days=days), 1)
            self.assertEqual(days, {'2026-12-29', '2026-12-30'})


if __name__ == '__main__':
    unittest.main()
