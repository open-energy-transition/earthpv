"""Preflight and registration share this geographic bounds check."""
import argparse
import unittest

from scripts.new_region import parse_bbox


class RegionBounds(unittest.TestCase):
    def test_valid_bounds(self):
        self.assertEqual(parse_bbox("-73.6, -55.1, -53.6, -21.7"), (-73.6, -55.1, -53.6, -21.7))
        self.assertEqual(parse_bbox("-180,-90,180,90"), (-180, -90, 180, 90))

    def test_rejects_impossible_coordinates(self):
        for text in ("-181,0,1,1", "0,0,181,1", "0,-91,1,1", "0,0,1,91",
                     "0,0,inf,2", "-inf,0,1,2", "0,0,1 0,1"):
            with self.subTest(text=text), self.assertRaises((argparse.ArgumentTypeError, ValueError)):
                parse_bbox(text)
