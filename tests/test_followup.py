"""Offline checks for district accounting, independent sheets and roof sensitivity."""

import csv
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import box

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fetch_shimada_lidar import EXTRA, TILES
from higashikagawa_review import partition
from shimada_extra import rank_sheets, sample_sheet
from shimada_lidar import tile_bounds
from shimada_review import boundary_table, classify_missing


def rows(filename):
    with (ROOT / "results" / filename).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


class AuditTests(unittest.TestCase):
    def test_small_complete_footprints_only(self):
        def shape(tile, width, dx=0):
            x, y, *_ = tile_bounds(tile)
            return box(x + dx, y + 5, x + dx + width, y + 8)

        geo = [
            shape(EXTRA[0], 3),
            shape(EXTRA[0], 10),
            shape(TILES[0], 3),
            shape(EXTRA[1], 3, 399),
            shape(EXTRA[1], 4),
        ]
        g = gpd.GeoDataFrame(
            {
                "geom_ok": True,
                "storeys": np.nan,
                "pair_ok": True,
                "ref_valid": True,
                "height_type": "2",
                "ref_h_m": [8.0, 3.0, 4.0, 5.0, np.nan],
            },
            geometry=geo,
            crs=6676,
        )
        ranking = rank_sheets(g)
        self.assertEqual(ranking.index.tolist(), [EXTRA[0], EXTRA[1]])
        self.assertEqual(ranking.small.tolist(), [1, 1])
        self.assertEqual(ranking.matched.tolist(), [1, 0])
        g.ref_h_m *= 10
        pd.testing.assert_frame_equal(rank_sheets(g), ranking)

    def test_inset_too_few_points_never_replaces_original(self):
        x, y, *_ = tile_bounds(EXTRA[0])
        g = gpd.GeoDataFrame(
            {
                "geom_ok": [True, True],
                "base_m": 3.0,
                "ground_coverage": 1.0,
                "ground_range_m": 0.0,
            },
            geometry=[
                box(x + 1, y + 1, x + 4, y + 4),
                box(x + 6, y + 4, x + 6.9, y + 8),
            ],
            crs=6676,
        )
        stats = pd.DataFrame(
            {
                "point_count": [60, 25, 10, 0],
                "lp_roof_m": [10, 8, 12, np.nan],
                "iqr_m": 1.0,
                "ground_fraction": 0.0,
            }
        )
        with patch("shimada_extra.read_tile", return_value=(stats, {})) as read:
            out, _ = sample_sheet(g, EXTRA[0], Path("."))
        self.assertTrue(read.call_args.args[2][-1].is_empty)
        self.assertEqual(out.lp_h_m.tolist(), [7, 5])
        self.assertEqual(out.change_m.iloc[0], 2)
        self.assertTrue(np.isnan(out.change_m.iloc[1]))

    def test_sensitivity_excludes_missing_and_does_not_use_reference_to_flag(self):
        g = pd.DataFrame(
            {
                "change_m": [1.0, -1.1, np.nan, 2.0],
                "lp_error": [0.1, 0.6, 0.4, np.nan],
                "storeys": np.nan,
                "review": False,
                "use_lp": True,
            }
        )
        t = boundary_table(g).set_index("group")
        self.assertEqual(
            t.n.to_dict(),
            {
                "comparable": 3,
                "shift_over_1m": 2,
                "shift_at_most_1m": 1,
                "no_inner_comparison": 1,
            },
        )
        self.assertEqual(t.loc["shift_over_1m", "checked"], 1)
        self.assertEqual(t.loc["shift_over_1m", "closer"], 1)

    def test_missing_is_an_exclusive_partition(self):
        g = pd.DataFrame(
            {
                "storeys": [np.nan] * 4 + [1.0],
                "lp_h_m": [np.nan, 1.99, 2.0, 2.0, 10.0],
                "iqr_m": [0.0, 7.0, 5.1, 5.0, 1.0],
                "review": [False, True, True, False, False],
                "use_lp": [False, False, False, True, True],
            }
        )
        self.assertEqual(
            classify_missing(g).decision.tolist(),
            ["withhold", "low", "wide", "candidate"],
        )

    def test_height_null_and_terrain_hold_are_separate(self):
        g = pd.DataFrame(
            {
                "status": ["height_missing"] * 2 + ["solid"] * 3,
                "storeys": [np.nan, np.nan, 1, 1, 1],
                "est_h_m": [np.nan, np.nan, 5, 5, 5],
                "roof_m": [np.nan, np.nan, 8, 8, 8],
                "area_m2": [0.1, 1, 0.2, 8, 20],
                "ground_range_m": [1, 1, 6, 5, 1],
                "review": ["small_area", "", "small_area+terrain", "terrain", ""],
                "district_code": "1",
                "district": "A",
            }
        )
        result, held = partition(g)
        self.assertEqual(len(held), 2)
        self.assertEqual(result.iloc[0, 2:].tolist(), [2, 0, 1, 1, 1, 1, 1])

    def test_district_audit_reconciles_each_row(self):
        previous = {r["district_code"]: r for r in rows("districts_37207.csv")}
        data = rows("districts_37207_review.csv")
        self.assertEqual(len(data), 35)
        for r in data:
            orig = previous.pop(r["district_code"])
            self.assertEqual(
                int(orig["height_missing"]),
                sum(
                    int(r[k])
                    for k in (
                        "fill_candidate",
                        "review_tiny_missing",
                        "await_roof_data",
                    )
                ),
            )
            self.assertEqual(
                int(orig["solid_review"]),
                int(r["hold_tiny_solid"]) + int(r["hold_terrain_solid"]),
            )
            self.assertEqual(
                int(orig["solids"]),
                int(orig["solid_review"]) + int(r["solid_without_flag"]),
            )
        self.assertFalse(previous)
        self.assertEqual(sum(int(r["await_roof_data"]) for r in data), 5470)

    def test_extra_tables_match_and_are_separate(self):
        manifest = rows("shimada_extra_tiles.csv")
        self.assertEqual({r["tile"] for r in manifest}, set(EXTRA))
        self.assertTrue(set(EXTRA).isdisjoint(TILES))
        self.assertEqual(sum(int(r["points"]) for r in manifest), 17538656)
        total, *tiles = rows("shimada_extra_coverage.csv")
        for k in total.keys() - {"tile"}:
            self.assertEqual(int(total[k]), sum(int(r[k]) for r in tiles))
        self.assertEqual(int(total["footprints"]), 688)
        for fname in ("shimada_review_groups.csv", "shimada_review_sizes.csv"):
            src = [r for r in rows(fname) if r["cohort"] == "extra"]
            self.assertEqual(
                sum(int(r["checked"]) for r in src), int(total["filled_checked"])
            )
            self.assertEqual(
                sum(int(r.get("missing", r.get("n"))) for r in src),
                int(total["storeys_missing"]),
            )
        matched, *_ = rows("shimada_review_boundary.csv")
        self.assertEqual(
            int(matched["checked"]), int(total["common"]) + int(total["filled_checked"])
        )
