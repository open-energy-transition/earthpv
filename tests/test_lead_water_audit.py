"""Exercise the production decision on controlled water fractions."""
import unittest
from unittest.mock import patch

import geopandas as gpd
import pandas as pd
from shapely.geometry import box

from scripts.audit_lead_water import audit


class LeadWaterAudit(unittest.TestCase):
    def setUp(self):
        self.leads = gpd.GeoDataFrame({
            "candidate_id": ["d", "a", "c", "b"],
            "placement": ["rooftop", "ground_adjacent", "no_building", "no_building"],
            "steep_review": [False, False, False, True],
        }, geometry=[box(i, 35, i + 0.001, 35.001) for i in range(4)], crs=4326)

    def test_preserves_order_and_distinguishes_missing_coverage(self):
        water = pd.DataFrame({"ever_wet_frac": [1, 0.25, None, 1]})
        with patch("earthpv.surface_water.water_history", return_value=water):
            report = audit(self.leads)
        self.assertEqual(report.candidate_id.tolist(), ["d", "a", "c", "b"])
        self.assertEqual(report.would_drop.tolist(), [False, True, False, False])
        self.assertTrue(pd.isna(report.ever_wet_frac.iloc[2]))
        self.assertNotIn("would_drop", self.leads)

    def test_rejects_ambiguous_inputs_before_fetching(self):
        with patch("earthpv.surface_water.water_history") as fetch:
            for bad in (self.leads.iloc[:0], self.leads.assign(placement=None),
                        pd.concat([self.leads, self.leads])):
                with self.assertRaises(ValueError):
                    audit(bad)
            fetch.assert_not_called()
