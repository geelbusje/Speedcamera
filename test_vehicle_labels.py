"""Exercise recognition decisions without starting the NAS or downloading models."""
import ast
import json
import math
from functools import lru_cache
from pathlib import Path
import unittest


def recognition_functions():
    tree = ast.parse(Path(__file__).with_name('nas.py').read_text())
    names = {'COLORS', 'VEHICLES', 'recognition_features', 'learned_label', 'classify_vehicle', 'VehicleRecognition'}
    nodes = [node for node in tree.body if
             isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name in names or
             isinstance(node, ast.Assign) and any(
                 isinstance(target, ast.Name) and target.id in names for target in node.targets)]
    scope = {'json': json, 'math': math, 'lru_cache': lru_cache}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), 'nas.py', 'exec'), scope)
    return scope


class VehicleLabels(unittest.TestCase):
    def setUp(self):
        self.api = recognition_functions()
        self.palette = [float(color == 'Rood') for color in self.api['COLORS']]
        self.shape = [.3] + [0.] * 96

    def classify(self, kind=7, samples=(), **options):
        return self.api['classify_vehicle'](kind, self.palette, self.shape, 180, samples, **options)

    def sample(self, vehicle):
        return {'features': json.dumps([self.palette, self.shape]), 'color': 'Rood', 'vehicle': vehicle}

    def test_expanded_categories(self):
        for label in ('Tractor', 'Vrachtwagen', 'Bus', 'Fiets', 'Bestelauto'):
            self.assertIn(label, self.api['VEHICLES'])

    def test_broad_car_detection_stays_unknown(self):
        self.assertEqual(self.classify(), ('Rood', 'Onbekend'))

    def test_two_confirmed_examples_recognize_tractor(self):
        self.assertEqual(self.classify(samples=[self.sample('Tractor')] * 2), ('Rood', 'Tractor'))

    def test_one_example_or_conflicting_labels_stays_unknown(self):
        self.assertEqual(self.classify(samples=[self.sample('Tractor')])[1], 'Onbekend')
        self.assertEqual(self.classify(samples=[self.sample('Tractor'), self.sample('Bestelauto')])[1], 'Onbekend')

    def test_infrared_has_no_reliable_colour(self):
        self.assertEqual(self.classify(samples=[self.sample('Tractor')] * 2, dark=True), ('Onbekend', 'Tractor'))

    def test_bus_truck_and_motorcycle_are_distinct(self):
        for kind, label in ((6, 'Bus'), (107, 'Vrachtwagen'), (14, 'Motorfiets')):
            self.assertEqual(self.classify(kind)[1], label)

    def test_truck_candidate_reaches_tracker(self):
        detector = self.api['VehicleRecognition'].__new__(self.api['VehicleRecognition'])
        candidates = detector.candidates([(0, 107, .9, .1, .1, .8, .8)], [(50, 50)], (100, 100))
        self.assertEqual(candidates[0][1], 107)

    def test_mixed_colour_is_unknown(self):
        self.palette = [1 / len(self.palette)] * len(self.palette)
        self.assertEqual(self.classify()[0], 'Onbekend')


if __name__ == '__main__':
    unittest.main()
