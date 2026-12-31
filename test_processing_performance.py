"""Check archive lookups and caching without changing recognition decisions."""
import ast
import json
import random
import sqlite3
import unittest
from pathlib import Path
from unittest.mock import patch

import nas


def archive_sql():
    tree = ast.parse(Path(nas.__file__).read_text())
    statements = [node.value for node in ast.walk(tree) if isinstance(node, ast.Constant)
                  and isinstance(node.value, str)]
    index = next(sql for sql in statements if 'CREATE INDEX IF NOT EXISTS recognition_labelled' in sql)
    query = next(sql for sql in statements if 'SELECT features, color, vehicle FROM recognition' in sql)
    return index, query


class ProcessingPerformance(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        self.db.execute('CREATE TABLE recognition(name TEXT PRIMARY KEY, features TEXT, color TEXT, vehicle TEXT)')
        index, self.query = archive_sql()
        self.db.execute(index)
        nas.recognition_features.cache_clear()

    def legacy_rows(self):
        return [tuple(row) for row in self.db.execute('''SELECT features, color, vehicle FROM recognition
            WHERE color IS NOT NULL OR vehicle IS NOT NULL ORDER BY rowid DESC LIMIT 1000''')]

    def test_exact_latest_1000_examples_and_index_plan(self):
        self.db.executemany('INSERT INTO recognition VALUES (?,?,?,?)',
            [(str(i), json.dumps([[i], [i]]), 'Rood' if i % 2 else None,
              'Tractor' if i % 3 else None) for i in range(4000)])
        self.assertEqual([tuple(row) for row in self.db.execute(self.query)], self.legacy_rows())
        plan = ' '.join(row[3] for row in self.db.execute('EXPLAIN QUERY PLAN ' + self.query))
        self.assertIn('recognition_labelled', plan)
        self.assertNotIn('TEMP B-TREE', plan)

    def test_index_tracks_corrections_and_deletions(self):
        self.db.executemany('INSERT INTO recognition VALUES (?,?,NULL,NULL)',
                            [('a', '[[1],[1]]'), ('b', '[[2],[2]]')])
        for sql in ["UPDATE recognition SET vehicle='Tractor' WHERE name='a'",
                    "UPDATE recognition SET color='Groen' WHERE name='b'",
                    "UPDATE recognition SET vehicle=NULL WHERE name='a'",
                    "DELETE FROM recognition WHERE name='b'"]:
            self.db.execute(sql)
            self.assertEqual([tuple(row) for row in self.db.execute(self.query)], self.legacy_rows())

    def test_colour_and_type_share_decoding_and_new_labels_take_effect(self):
        encoded = json.dumps([[.1, .9], [.2, -.1]])
        samples = [{'features': encoded, 'color': 'Groen', 'vehicle': 'Tractor'}] * 2
        with patch.object(nas.json, 'loads', wraps=json.loads) as loads:
            self.assertEqual(nas.learned_label([.1, .9], samples, 0, 'color', .12), 'Groen')
            self.assertEqual(nas.learned_label([.2, -.1], samples, 1, 'vehicle', .13), 'Tractor')
            samples = [dict(sample, vehicle='Bestelauto') for sample in samples]
            self.assertEqual(nas.learned_label([.2, -.1], samples, 1, 'vehicle', .13), 'Bestelauto')
            self.assertEqual(loads.call_count, 1)

    def test_cached_labels_match_uncached_labels(self):
        rng = random.Random(5431)
        samples = [{'features': json.dumps([[rng.random() for _ in range(13)],
                                           [rng.random() for _ in range(97)]]),
                    'color': rng.choice(['Rood', 'Groen', None]),
                    'vehicle': rng.choice(['Tractor', 'Bestelauto', None])} for _ in range(50)]
        for feature, column, size in [(0, 'color', 13), (1, 'vehicle', 97)]:
            for _ in range(20):
                vector = [rng.random() for _ in range(size)]
                actual = nas.learned_label(vector, samples, feature, column, .5)
                with patch.object(nas, 'recognition_features', json.loads):
                    expected = nas.learned_label(vector, samples, feature, column, .5)
                self.assertEqual(actual, expected)
        self.assertEqual(nas.recognition_features.cache_info().maxsize, 1024)


if __name__ == '__main__':
    unittest.main()
