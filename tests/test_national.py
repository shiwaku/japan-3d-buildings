"""Test the inventory snapshot and the selection rules without network access."""

import csv
import sys
import unittest
from collections import Counter
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from height_policy import Candidate, choose_height
from municipalities import lookup


def read(path):
    with (ROOT / path).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


class InventoryTests(unittest.TestCase):
    def test_planning_memberships_and_codes(self):
        rows = read("docs/municipalities.csv")
        codes = {r["市区町村コード"] for r in rows}
        self.assertEqual(len(rows), 1374)
        self.assertEqual(len(codes), len(rows))
        self.assertTrue(all(len(c) == 5 and c.isdecimal() for c in codes))
        self.assertIn("04216", codes)
        self.assertNotIn("04423", codes)
        self.assertEqual(
            Counter(r["市区町村"][-1] for r in rows),
            {"市": 786, "区": 23, "町": 529, "村": 36},
        )
        areas = [
            (r["都道府県"], s) for r in rows for s in r["都市計画区域"].split("／")
        ]
        self.assertEqual(len(areas), 1528)
        self.assertEqual(len(set(areas)), 997)

    def test_catalog_and_survey_are_distinct(self):
        rows = read("docs/municipalities.csv")
        links = [r for r in rows if r["PLATEAU配布ページ"]]
        self.assertEqual(len(links), 291)
        self.assertEqual(sum(r["市区町村"].endswith("区") for r in links), 23)
        for r in links:
            self.assertIn("-" + r["市区町村コード"] + "-", r["PLATEAU配布ページ"])
        confirmed = {
            r["市区町村コード"] for r in rows if r["基礎調査資料"] == "建物ポリゴン"
        }
        expected = {
            r["市区町村コード"] for r in read("docs/building-polygon-inventory.csv")
        }
        self.assertEqual(confirmed, expected)
        self.assertEqual(sum(bool(r["基礎調査資料URL"]) for r in rows), 283)
        self.assertEqual(sum(r["市区町村コード"] in confirmed for r in links), 5)
        for r in rows:
            if r["検証資料"]:
                self.assertTrue((ROOT / "docs" / r["検証資料"]).is_file())
        leads = {r["都道府県"] for r in read("docs/point-cloud-sources.csv")}
        self.assertEqual(len(leads), 20)
        self.assertEqual(sum(r["都道府県"] in leads for r in rows), 676)
        self.assertEqual(
            sum(r["一次調査の都道府県別点群資料"] == "資料あり" for r in rows), 676
        )

    def test_wrong_catalog_code_rejected(self):
        key = ("香川県", "東かがわ市")
        with self.assertRaises(ValueError):
            lookup(key, "37207", {key: "https://example.org/plateau-37201-2022"})
        self.assertEqual(lookup(key, "37207", {})[0], "掲載名未確認")

    def test_kagawa_partition(self):
        data = read("results/kagawa_candidates.csv")
        self.assertEqual(len(data), 9)
        for r in data:
            n = sum(
                int(r[k])
                for k in ("試作候補", "高さあり要確認", "階数のみ", "両方なし")
            )
            self.assertEqual(n, int(r["総件数"]))
        for key in ("総件数", "試作候補", "高さあり要確認"):
            self.assertEqual(sum(int(r[key]) for r in data[:-1]), int(data[-1][key]))
        self.assertEqual(int(data[-1]["試作候補"]), 130123)


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.lp = Candidate("airborne", 7.2, "sample-tile", True, True)
        self.rule = Candidate("storeys", 8.04, "floor-rule", True, True)
        self.native = Candidate("plateau_lod1", 7.5, "lod1", True, True)

    def choose(self, *items, footprint_ok=True, ground_ok=True):
        return choose_height(items, footprint_ok=footprint_ok, ground_ok=ground_ok)

    def test_priority_independent_of_input_order(self):
        result = self.choose(self.rule, self.lp, self.native)
        self.assertEqual(result.selected, self.native)
        self.assertEqual(result.status, "solid_candidate")
        self.assertEqual(self.choose(self.rule, self.lp).selected, self.lp)
        attr = replace(self.rule, method="survey_attribute")
        self.assertEqual(self.choose(self.rule, attr).selected, attr)
        self.assertEqual(self.choose(attr, ground_ok=False).status, "height_only")
        self.assertEqual(self.choose(self.lp, footprint_ok=False).status, "review")

    def test_unusable_candidate_never_substituted(self):
        for changes in (
            {"height_m": 0},
            {"height_m": float("nan")},
            {"height_m": float("inf")},
            {"source": " "},
            {"aligned": False},
            {"reuse_checked": False},
            {"flags": ("wide", "inner_shift")},
        ):
            bad = replace(self.lp, **changes)
            self.assertEqual(self.choose(bad).status, "review")
            self.assertEqual(self.choose(bad, self.rule).selected, self.rule)
        self.assertEqual(
            self.choose(replace(self.lp, height_m=None)).status, "height_missing"
        )
        self.assertEqual(self.choose().status, "height_missing")

    def test_multiple_editions_and_unknown_methods_rejected(self):
        with self.assertRaises(ValueError):
            self.choose(self.lp, self.lp)
        with self.assertRaises(ValueError):
            self.choose(replace(self.lp, method="dem"))
