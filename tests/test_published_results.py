"""Check the published aggregates without downloading individual buildings."""

import csv
import json
import unittest
from pathlib import Path

RESULTS = Path(__file__).resolve().parents[1] / "results"


def records(name):
    with (RESULTS / name).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def total(rows, key):
    return sum(int(row[key]) for row in rows)


class PublishedResults(unittest.TestCase):
    def test_districts_partition_city(self):
        city = json.loads((RESULTS / "higashikagawa.json").read_text(encoding="utf8"))
        rows = records("districts_37207.csv")
        self.assertEqual(len(rows), 35)
        self.assertEqual(len({r["district_code"] for r in rows}), len(rows))
        for r in rows:
            n = int(r["footprints"])
            solids = int(r["solids"])
            self.assertEqual(n, solids + int(r["height_missing"]))
            self.assertLessEqual(int(r["solid_review"]), solids)
            self.assertEqual(round(100 * solids / n, 2), float(r["solid_pct"]))
        for key in (
            "footprints",
            "height_missing",
            "ground_available",
            "solids",
            "solid_review",
        ):
            self.assertEqual(total(rows, key), city[key])
        self.assertEqual(sum(city["solid_height_counts_m"].values()), city["solids"])
        self.assertEqual(city["solids"] - city["solid_review"], 22526)

    def test_shimada_totals_and_coverage(self):
        rows = records("shimada_lidar_coverage.csv")
        combined, *tiles = rows
        self.assertEqual(combined["tile"], "all")
        manifest = records("shimada_lidar_tiles.csv")
        self.assertEqual(len(tiles), len(manifest))
        self.assertEqual({r["tile"] for r in tiles}, {r["tile"] for r in manifest})
        self.assertEqual(total(manifest, "points"), 21548217)
        for key in combined.keys() - {"tile"}:
            self.assertEqual(total(tiles, key), int(combined[key]))
        for r in rows:
            missing = int(r["storeys_missing"])
            self.assertEqual(int(r["footprints"]), int(r["storeys_known"]) + missing)
            self.assertEqual(missing, int(r["filled"]) + int(r["unfilled"]))
        sizes = records("shimada_lidar_sizes.csv")
        for label, field in (
            ("missing", "storeys_missing"),
            ("checked", "filled_checked"),
            ("review", "filled_review"),
            ("candidates", "filled"),
        ):
            self.assertEqual(total(sizes, label), int(combined[field]))
        self.assertEqual(
            total(sizes, "unflagged") + total(sizes, "review"),
            total(sizes, "candidates"),
        )
        self.assertEqual(total(sizes, "unflagged"), 319)

    def test_reference_groups_do_not_change_the_pilot_count(self):
        pilot = records("summary.csv")
        self.assertEqual(total(pilot, "n"), 107153)
        baseline = records("shimada_lidar_baselines.csv")
        self.assertEqual(len(baseline), 4)
        metrics = records("shimada_lidar_metrics.csv")
        by_group = {(r["group"], r["method"]): r for r in metrics if r["tile"] == "all"}
        paired = by_group["common", "lidar"]
        self.assertEqual({r["n"] for r in baseline}, {paired["n"]})
        self.assertEqual(int(paired["n"]), 262)
        for key, name in (("lidar", "lidar"), ("kagawa_rule", "storeys")):
            method = next(r for r in baseline if r["method"] == key)
            for field in ("n", "mae_m", "within_3_pct"):
                self.assertEqual(method[field], by_group["common", name][field])
        self.assertEqual(int(by_group["missing", "lidar"]["n"]), 120)
        self.assertEqual(int(by_group["missing_no_review", "lidar"]["n"]), 119)
