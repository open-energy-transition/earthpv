"""The compose estimate covers cells touched by the bounding box."""
import contextlib
import io
import unittest

from scripts.new_region import estimate_cost


class RegionCost(unittest.TestCase):
    def test_global_lattice(self):
        for bbox, count in [((0.09, 0.09, 0.11, 0.11), 4),
                            ((-0.02, -0.01, 0.02, 0.01), 4),
                            ((0.2, 0.1, 0.3, 0.2), 1),
                            ((-73.6, -55.1, -53.6, -21.7), 66800)]:
            with self.subTest(bbox=bbox), contextlib.redirect_stdout(io.StringIO()) as out:
                estimate_cost(bbox)
                self.assertIn(f" {count:,} cells of 0.1 degree", out.getvalue())
