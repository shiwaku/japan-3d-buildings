"""Offline tests for coverage joins, source-specific checks and published counts."""

import csv
import sys
import unittest
from collections import Counter
from hashlib import sha256
from pathlib import Path

import numpy as np
import shapely as sh

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from higashikagawa_sources import SOURCES, classify
from municipal_mesh import CODE, aggregate, centers, consolidate, municipal_index
from plateau_inventory import build
from source_index import check_snapshot, mesh3


def read(path):
    with (ROOT / path).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def region(west, east, source):
    return sh.box(west, 0, east, 10), {"原典資料": source, "作成年度": source[:3]}


class CoverageTests(unittest.TestCase):
    def test_polygon_crosses_boundary_and_point_disagrees(self):
        left, right = SOURCES
        one = [region(0, 5, left), region(5, 10, right)]
        five = [region(0, 6, left), region(6, 10, right), region(6, 10, right)]
        shapes = [sh.box(1, 1, 2, 2), sh.box(4, 1, 7, 2), sh.box(7, 1, 9, 2)]
        df = classify(shapes, sh.point_on_surface(shapes), one, five)
        self.assertEqual(df.only_R01H0059.tolist(), [1, 0, 0])
        self.assertEqual(df.only_R02H0039.tolist(), [0, 0, 1])
        self.assertEqual(df.both_surveys.tolist(), [0, 1, 0])
        self.assertEqual(df.different_at_point.tolist(), [0, 1, 0])
        with self.assertRaises(ValueError):
            classify(shapes, sh.point_on_surface(shapes), one, five[:1])

    def test_ward_and_mesh_deduplication(self):
        index = municipal_index()
        self.assertEqual(consolidate("01101", "札幌市中央区", index), "01100")
        self.assertEqual(consolidate("22132", "浜松市東区", index), "22130")
        self.assertEqual(consolidate("13101", "千代田区", index), "13101")
        self.assertEqual(consolidate("13104", "新宿区", index), "13104")
        with self.assertRaises(ValueError):
            consolidate("37207", "さぬき市", index)
        self.assertEqual(mesh3(4110, 2746), "51343206")
        point = centers(np.array([51343206]))[0]
        self.assertAlmostEqual(point.x, 134.33125)
        self.assertAlmostEqual(point.y, 34.25 + 1 / 240)
        memberships = {
            "37207": np.array([51343206, 51343207]),
            "other": np.array([51343206]),
        }
        poly = sh.box(134.325, 34.25, 134.3375, 34.2584)
        df = aggregate(memberships, {"37207": index["37207"]}, {"test": [poly, poly]})
        self.assertEqual(df.iloc[0, 3:].tolist(), [2, 1, 1, 0])

    def test_no_silent_snapshot_replacement(self):
        r = {"bytes": "3", "filename": "a", "sha256": sha256(b"abc").hexdigest()}
        check_snapshot(r, b"abc")
        with self.assertRaises(ValueError):
            check_snapshot(r, b"xyz")
        files = read("docs/source-index.csv")
        self.assertEqual(len(files), len({x["filename"] for x in files}))
        self.assertEqual(len(files), 74)
        for row in files:
            self.assertRegex(row["sha256"], "^[a-f0-9]{64}$")
            self.assertTrue(row["source_url"].startswith("https://"))

    def test_pending_reconciles_both_ways(self):
        prior = {
            r["district_code"]: r for r in read("results/districts_37207_review.csv")
        }
        districts = read("results/districts_37207_sources.csv")
        grid = read("results/mesh_37207_sources.csv")
        self.assertEqual(len(districts), 35)
        self.assertEqual(len({r["mesh3"] for r in grid}), 129)
        self.assertEqual(len(grid), 129)
        for r in districts:
            old = prior[r["district_code"]]
            self.assertEqual(old["district"], r["district"])
            self.assertEqual(old["await_roof_data"], r["pending"])
            self.assertEqual(
                int(old["height_missing"]),
                int(r["pending"]) + int(r["review_tiny_missing"]),
            )
        for rows in (districts, grid):
            fields = [
                "only_R01H0059",
                "only_R02H0039",
                "both_surveys",
                "different_at_point",
                "both_dem1",
                "both_dem5",
                "crosses_mesh",
                "under30_m2",
            ]
            self.assertEqual(
                [sum(int(r[f]) for r in rows) for f in fields],
                [1828, 3619, 23, 2, 20, 22, 113, 2014],
            )
            for r in rows:
                self.assertEqual(sum(int(r[k]) for k in fields[:3]), int(r["pending"]))
                self.assertLessEqual(
                    int(r["different_at_point"]), int(r["both_surveys"])
                )
        self.assertEqual(grid[0]["mesh3"], "51343206")
        n = 0
        for i, r in enumerate(grid, 1):
            n += int(r["pending"])
            self.assertEqual(int(r["rank"]), i)
            self.assertEqual(int(r["cumulative"]), n)
            self.assertAlmostEqual(float(r["cumulative_pct"]), round(100 * n / 5470, 2))
        self.assertEqual(
            [int(grid[i]["cumulative"]) for i in (0, 9, 20, 48, -1)],
            [221, 1585, 2760, 4402, 5470],
        )

    def test_gsi_overview_is_not_local_lidar_availability(self):
        rows = read("docs/municipal-mesh.csv")
        index = municipal_index()
        self.assertEqual([r[CODE] for r in rows], sorted(index))
        for row in rows:
            self.assertEqual(row["市区町村"], index[row[CODE]]["市区町村"])
            for tag in ("DEM1A", "DEM5A", "地理院点群"):
                self.assertLessEqual(
                    int(row[tag + "単独該当"]), int(row["単独メッシュ"])
                )
                self.assertLessEqual(int(row[tag + "単独該当"]), int(row[tag + "該当"]))
                self.assertLessEqual(int(row[tag + "該当"]), int(row["対象メッシュ"]))
        self.assertEqual(
            [sum(int(r[key]) > 0 for r in rows) for key in list(rows[0])[3:]],
            [1374, 1362, 1303, 1233, 1372, 1360, 259, 234],
        )
        for row in rows:
            if row[CODE] in {"37207", "22209", "13104", "13101"}:
                self.assertEqual(row["地理院点群該当"], "0")

    def test_delivery_metadata_and_open_data_links(self):
        rows = read("docs/plateau-buildings.csv")
        index = municipal_index()
        urls = {c for c, v in index.items() if v["PLATEAU配布ページ"]}
        codes = {r[CODE] for r in rows}
        self.assertEqual(len(codes), len(rows))
        self.assertEqual(len(codes), 298)
        self.assertEqual(
            codes - urls,
            {"27209", "27223", "38203", "39202", "39204", "39205", "39301"},
        )
        self.assertFalse(urls - codes)
        self.assertNotIn("37207", codes)
        self.assertEqual([r[CODE] for r in rows if r["照合"] != "一致"], ["12347"])
        self.assertEqual(
            Counter(r["CityGML地形"] for r in rows),
            {"収録": 294, "記載なし": 3, "未確認": 1},
        )
        self.assertEqual(
            [r[CODE] for r in rows if not r["建物を含むCityGML"]], ["16211"]
        )
        for row in rows:
            code = row[CODE]
            self.assertEqual(row["一覧URL年"], index[code]["リンク末尾の年"])
            self.assertIn("1", row["建築物LOD"].split("・"))
            if row["建物を含むCityGML"]:
                self.assertTrue(
                    row["建物を含むCityGML"].endswith(
                        f"/{code}-{row['整備年度']}/citygml.zip"
                    )
                )
                self.assertGreater(int(row["ZIPバイト数"]), 0)
            else:
                self.assertIn(code + "-bldg-lod1", row["CityGML未確認時のLOD1"])

    def test_catalog_rejects_mislabelling_and_mixed_years(self):
        base = {
            "city_code": "37207",
            "city": "東かがわ市",
            "pref": "香川県",
            "type_en": "bldg",
            "format": "3D Tiles",
            "lod": "1",
            "year": 2024,
            "ward_code": None,
            "registration_year": 2025,
            "spec": "4.1",
            "composite_url": "https://api.plateauview.mlit.go.jp/datacatalog/3dtiles/test",
        }
        index = municipal_index()
        for changes in ({"year": 2025}, {"city": "高松市"}, {"pref": "愛媛県"}):
            with self.assertRaises(ValueError):
                build({"datasets": [base, dict(base, **changes)], "citygml": []}, index)
        sample = build({"datasets": [base, dict(base)], "citygml": []}, index)
        self.assertEqual(len(sample), 1)
        self.assertEqual(sample.iloc[0]["CityGML地形"], "未確認")
