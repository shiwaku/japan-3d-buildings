"""Offline tests for the four-sheet comparison. No downloads or browser required."""

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import geopandas as gpd
import laspy
import numpy as np
import pandas as pd
from shapely.geometry import Polygon, box

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fetch_shimada_lidar import TILES, source_url
from shimada_ground import tag
from shimada_lidar import compare, estimate, read_tile, summarize, tile_bounds
from shimada_report import by_area, detail, path_data


class ShimadaTests(unittest.TestCase):
    def test_sheet_index_agrees_with_ground_grid(self):
        for tile in TILES:
            x, y, right, top = tile_bounds(tile)
            self.assertEqual((right - x, top - y), (400, 300))
            self.assertEqual(tag(x, top), tile.lower())
        with self.assertRaises(ValueError):
            tile_bounds("09LD3215")
        with self.assertRaises(ValueError):
            source_url("08OD0000")
        self.assertTrue(source_url("08OD3124").endswith("OD/31/08OD3124.zip"))

    def test_zipped_las_noise_hole_boundary_and_empty(self):
        left, bottom, right, top = tile_bounds(TILES[0])
        geom = Polygon(
            box(left, bottom, left + 20, bottom + 20).exterior,
            [box(left + 5, bottom + 5, left + 10, bottom + 10).exterior],
        )
        self.assertEqual(path_data(geom, left, top).count("Z"), 2)
        shapes = [geom, box(right - 20, top - 20, right - 1, top - 1)]
        las = laspy.create(point_format=3, file_version="1.2")
        # Last two points fix the header extent. The first is on a polygon edge.
        las.x = left + np.array([0, 1, 2, 3, 4, 7, 3, 4, 400, 0], float)
        las.y = bottom + np.array([2, 1, 2, 3, 4, 7, 3, 4, 300, 0], float)
        las.z = np.array([0, 10, 12, 14, 55, 80, 90, 99, 0, 0], float)
        las.classification = np.array([2, 2, 6, 6, 7, 6, 18, 6, 2, 2], dtype=np.uint8)
        las.withheld[7] = 1
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / (TILES[0].lower() + ".las")
            las.write(path)
            with ZipFile(path.with_suffix(".zip"), "w") as z:
                z.write(path, arcname=path.name)
            obs, rec = read_tile(path.with_suffix(".zip"), TILES[0], shapes)
        self.assertEqual(rec["points"], 10)
        self.assertEqual(rec["dropped"], 3)
        self.assertEqual(obs.point_count.tolist(), [3, 0])
        self.assertAlmostEqual(obs.ground_fraction[0], 1 / 3)
        self.assertEqual(obs.lp_roof_m[0], 12)
        self.assertEqual(obs.iqr_m[0], 2)
        self.assertTrue(np.isnan(obs.lp_roof_m[1]))

    def test_estimate_rejects_invalid_and_preserves_review(self):
        obs = pd.DataFrame(
            {
                "point_count": [10, 9, 20, 10, 25, 10, 50],
                "lp_roof_m": [14, 14, 16, 10, 11, 20, 16],
                "iqr_m": [0, 0, 0, 0, 0, 8, 0],
                "ground_fraction": [0, 0, 0, 0, 0, 0, 0.5],
            }
        )
        lp = estimate(
            obs,
            np.full(7, 5),
            np.full(7, 10),
            np.array([1, 1, 0.9, 1, 1, 1, 1]),
            np.zeros(7),
        )
        self.assertEqual(
            lp.lp_status[:4].tolist(),
            ["estimated", "too_few_points", "incomplete_ground", "nonpositive"],
        )
        np.testing.assert_allclose(lp.lp_h_m, [4, np.nan, np.nan, np.nan, 1, 10, 6])
        self.assertEqual(lp.review.tolist(), [False] * 4 + [True] * 3)

    def test_paired_vs_missing_and_unmatched(self):
        g = gpd.GeoDataFrame(
            {
                "tile": ["08OD3124"] * 5,
                "source_id": list("12345"),
                "pair_ok": [True] * 3 + [False, True],
                "ref_valid": [True] * 5,
                "height_type": ["2"] * 4 + ["0"],
                "gml_id": list("abcad"),
                "ref_h_m": [5, 4, 6, 100, 50],
                "est_h_m": [6, np.nan, 7, np.nan, np.nan],
                "storeys": [1, np.nan, 2, np.nan, np.nan],
                "lp_h_m": [5, 3, np.nan, 2, 1],
                "use_main": [True, False, True, False, False],
                "review": [False] * 4 + [True],
                "iqr_m": [0] * 5,
                "density": [10] * 5,
                "ground_range_m": [0] * 5,
                "ground_fraction": [0] * 5,
            },
            geometry=[box(i, 0, i + 1, 4) for i in range(5)],
            crs=6676,
        )
        result = compare(g)
        counts, scores = summarize(result)
        self.assertEqual(
            counts.loc[
                0, ["common", "filled", "filled_checked", "filled_review"]
            ].tolist(),
            [1, 3, 1, 1],
        )
        np.testing.assert_allclose(
            scores.loc[scores.tile.eq("all"), "mae_m"], [1, 0, 1, 1]
        )
        clean = detail(result)
        self.assertTrue(clean.loc[3:, "ref_h_m"].isna().all())
        np.testing.assert_allclose(clean.combined_h_m, [6, 3, 7, 2, np.nan])
        self.assertEqual(by_area(clean).iloc[0].unflagged, 2)
        g.loc[1, "gml_id"] = "a"
        with self.assertRaisesRegex(ValueError, "Repeated"):
            compare(g)
