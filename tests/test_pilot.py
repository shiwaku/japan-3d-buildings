"""Offline checks for the methods used in the local pilot."""

import sys
import unittest
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from lxml import etree
from shapely.geometry import Polygon, box

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cloud import edges_for, in_ring_system
from reference import GML, height_geometry
from summary import compare_floors, metrics
from survey import best_scores, kagawa_rule, repair


class PilotTests(unittest.TestCase):
    def test_solid_elevations(self):
        solid = etree.Element("solid")
        positions = etree.SubElement(solid, GML + "posList")
        positions.text = "0 0 2 0 1 2 0 1 11 0 0 11 0 0 2"
        self.assertEqual(height_geometry(solid), (2, 11, True))
        positions.text += " 0 0 7"
        self.assertFalse(height_geometry(solid)[2])

    def test_survey_tie_excluded(self):
        footprint = box(0, 0, 10, 10)
        a = repair(gpd.GeoDataFrame(geometry=[footprint], crs=6672))
        b = repair(gpd.GeoDataFrame(geometry=[footprint, footprint], crs=6672))
        pairs = best_scores(a, b)
        self.assertEqual(pairs.iloc[0].other_iou, 1)
        self.assertTrue((pairs.other_iou >= 0.5).all())

    def test_courtyard_is_excluded(self):
        shape = Polygon(box(0, 0, 10, 10).exterior, [box(3, 3, 6, 6).exterior])
        edges = edges_for(shape)
        self.assertTrue(in_ring_system(2.0, 2.0, edges))
        self.assertFalse(in_ring_system(5.0, 5.0, edges))

    def test_missing_storeys_and_coefficients(self):
        np.testing.assert_allclose(
            kagawa_rule([0, 1, 2, 3, 999]), [np.nan, 5.06, 8.04, 9.63, np.nan]
        )

    def test_transfer_uses_only_training_heights(self):
        train = pd.DataFrame(
            {"storeys": [2] * 100 + [5], "ref_h_m": [6.5] * 100 + [80.0]}
        )
        test = pd.DataFrame(
            {"storeys": [2, 5], "rule_h_m": [8.04, 16.05], "ref_h_m": [7.5, 16.05]}
        )
        row = compare_floors(train, test)[-1]
        self.assertEqual(row["fallback_n"], 1)
        self.assertAlmostEqual(row["mae_m"], 0.5)

    def test_absolute_difference_and_threshold(self):
        result = metrics([-3, 0, 6])
        self.assertEqual(result["mae_m"], 3)
        self.assertEqual(result["bias_m"], 1)
        self.assertAlmostEqual(result["within_3_pct"], 200 / 3)
