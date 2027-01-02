"""Synthetic data only. No source buildings, network or browser required."""

import json
import sys
import unittest
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely as sh

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from higashikagawa_light import attach_surveys, inline, mesh_assignments, package, paths


def demo():
    geometry = [
        sh.box(78000 + i * 20, 135000, 78010 + i * 20, 135008) for i in range(4)
    ]
    geometry[3] = sh.box(78060, 135000, 78060.05, 135000.1)
    return gpd.GeoDataFrame(
        {
            "source_id": ["23", "15", "147", "2"],
            "src_fid": [8, 3, 7, 4],
            "district": ["北", "南", "北", "西"],
            "structure_local": ["木造"] * 4,
            "usage_local": ["住宅"] * 4,
            "area_m2": sh.area(geometry),
            "status": ["solid", "height_missing", "solid", "height_missing"],
            "est_h_m": [8, np.nan, 5, np.nan],
            "storeys": [2, np.nan, 1, np.nan],
            "roof_m": [30, np.nan, 28, np.nan],
            "base_m": [22, 22, 23, 23],
            "ground_range_m": [1, 1, 7, 1],
            "review": ["", "", "terrain", "small_area"],
        },
        geometry=geometry,
        crs=6672,
    )


def observations(g):
    candidate = g.iloc[[1]]
    mesh, _ = mesh_assignments(
        g.geometry.to_crs(6668), g.representative_point().to_crs(6668)
    )
    return candidate, pd.DataFrame(
        {
            "mesh3": [mesh[1]],
            "only_R01H0059": [0],
            "only_R02H0039": [0],
            "both_surveys": [1],
            "rank": [1],
        }
    )


class LightMapTests(unittest.TestCase):
    def test_data_blocks_preserve_footprints_storeys_and_nulls(self):
        g = demo()
        subset, s = observations(g)
        merged = attach_surveys(g.iloc[::-1], subset, s)
        meta, blocks = package(merged, s)
        self.assertEqual(meta["cells"][0]["rank"], 1)
        self.assertEqual(
            [
                sum(c[key] for c in meta["cells"])
                for key in ("total", "held", "pending", "tiny")
            ],
            [4, 1, 1, 1],
        )
        records = {}
        for block in blocks:
            rows = json.loads(block.split(">", 1)[1].split("<", 1)[0])
            for r in rows:
                self.assertIn(f"\n[{r[0]},", block)
                records[r[0]] = r
        self.assertEqual(len(records), 4)
        self.assertEqual(records[15][4:6], [None, None])
        self.assertEqual(records[15][10], 3)
        self.assertEqual(records[23][4:6], [8, 2])
        self.assertEqual(records[147][9:11], ["terrain", 0])
        self.assertEqual(records[2][9:11], ["small_area", 0])

    def test_invalid_links_stop_before_rendering(self):
        g = demo()
        subset, s = observations(g)
        for mismatch in [s.assign(only_R01H0059=1), s.assign(mesh3="00000000")]:
            with self.assertRaises(ValueError):
                attach_surveys(g, subset, mismatch)
        bad = attach_surveys(g, subset, s)
        bad.loc[1, "roof_m"] = 0
        with self.assertRaises(ValueError):
            package(bad, s)

    def test_rings_keep_courtyards_and_reject_collapsed_shapes(self):
        shell = sh.box(130000, 130000, 130010, 130008)
        ring = shell.difference(sh.box(130002, 130002, 130003, 130003))
        path = paths(gpd.GeoSeries([ring]))[0]
        self.assertEqual(path.count("M"), 2)
        self.assertIn("2.0,6.0", path)
        with self.assertRaises(ValueError):
            paths(gpd.GeoSeries([sh.box(0, 0, 0.00001, 0.00001)]))

    def test_json_cannot_close_an_inline_data_block(self):
        s = "</script><!--入力-->"
        self.assertNotIn("<", inline([s]))
        self.assertEqual(json.loads(inline([s])), [s])
        with self.assertRaises(ValueError):
            inline(np.nan)


if __name__ == "__main__":
    unittest.main()
