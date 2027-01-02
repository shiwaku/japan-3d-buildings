"""Offline regression checks for the Shizuoka coverage and height samples."""

import csv
import sys
import unittest
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import numpy as np
import pandas as pd
import shapely as sh

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fetch_shimada_lidar import EXTRA, TILES, source_url
from shimada_lidar import samples, tile_bounds
from virtual_heights import candidates, check_overlaps, components, ground, summarize
from virtual_index import asset, bounds, index_url, listing, parse_page, sheet
from virtual_mesh import PILOTS, classify
from virtual_mesh import summarize as coverage


def read(name):
    with (ROOT / name).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def example(keys, more="false", start=""):
    objects = "".join(
        f'<Contents><Key>{k}</Key><Size>34</Size><ETag>"{"1" * 32}"</ETag></Contents>'
        for k in keys
    )
    return (
        f'<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
        f"<Name>virtual-shizuoka</Name><Prefix>2021/LP/Grid/</Prefix>"
        f"<StartAfter>{start}</StartAfter><KeyCount>{len(keys)}</KeyCount>"
        f"<IsTruncated>{more}</IsTruncated>{objects}</ListBucketResult>"
    ).encode()


class TestGrid(unittest.TestCase):
    def test_coordinate_directions(self):
        for name in TILES + EXTRA:
            self.assertEqual(bounds(name), tuple(tile_bounds(name)))
            self.assertEqual(source_url(name), asset(name, "Original"))
        self.assertEqual(bounds("08OC3609"), (-52400, -129300, -52000, -129000))
        self.assertEqual(bounds("08OD2464"), (-22400, -128100, -22000, -127800))
        for gx in (-201, -101, -100, -1, 0, 1, 99, 100):
            for gy in (-501, -500, -401, -400, -1, 0, 1, 99, 100):
                left, bottom, right, top = bounds(sheet(gx, gy))
                self.assertEqual(
                    (left, bottom, right - left, top - bottom),
                    (400 * gx, 300 * gy, 400, 300),
                )
        with self.assertRaises(ValueError):
            bounds("09OD3124")

    def test_partial_page_duplicate_token_and_changed_order(self):
        a, b = (
            "2021/LP/Grid/08/OD/31/08OD3124.zip",
            "2021/LP/Grid/08/OD/31/08OD3196.zip",
        )
        rows, more = parse_page(example([b], start=a), "Grid", a)
        self.assertFalse(more)
        self.assertEqual(rows[0][:2], (b, 34))
        self.assertTrue(
            index_url("Grid", a).endswith("start-after=" + a.replace("/", "%2F"))
        )
        for page in [
            example([a], more="true"),
            example([a, a]),
            example([b, a]),
            example([b], start=a),
            example([a.replace("Grid", "Ground")]),
            b"<!DOCTYPE xml>",
        ]:
            with self.assertRaises(ValueError):
                parse_page(page, "Grid", "")

    def test_variants_never_overwrite_canonical_key(self):
        base = "2021/LP/Grid/08/OD/31/"
        keys = [base + x for x in ("08OD3124.zip", "08OD3124_2.zip", "08od3124.zip")]
        with TemporaryDirectory() as cache:
            file = Path(cache, "s3-2021-Grid-1.xml")
            file.write_bytes(example(keys))
            info = listing(cache, "Grid")
            self.assertEqual(info.sizes, {"08OD3124": 34})
            self.assertEqual(info.summary[2:6], (3, 102, 1, 2))
            file.write_bytes(example([base + "08OD3224.zip"]))
            with self.assertRaises(ValueError):
                listing(cache, "Grid")

    def test_shape_at_edges_and_selection(self):
        boxes = [
            sh.box(0.25, 0.25, 399.75, 299.75),
            sh.box(0.24, 0.25, 1.5, 2),
            sh.box(390, 20, 405, 21),
            sh.box(20, 2, 20.8, 3),
            sh.Polygon(),
            None,
            sh.box(-2, -2, -1, -1),
            sh.Polygon([(0, 0), (1, 1), (1, 0), (0, 1)]),
        ]
        tags = classify(boxes)
        self.assertEqual(
            list(tags),
            [
                "08JE9090",
                "edge",
                "edge",
                "small",
                "invalid",
                "invalid",
                "08KD0909",
                "invalid",
            ],
        )
        self.assertEqual(
            coverage(Counter(tags), {"08JE9090": 80_000_000}),
            (8, 3, 1, 2, 1, 1, 1, "08JE9090", 1, 80_000_000),
        )
        self.assertEqual(
            coverage(Counter(B=3, C=4, A=3), {"B": 1, "C": 80_000_001, "A": 2})[-3:],
            ("A", 3, 2),
        )
        self.assertEqual(coverage(Counter(), {})[-3:], ("", 0, 0))

    def test_boundary_interpolation_and_missing(self):
        tile = "08OD2464"
        x, _, _, y = bounds(tile)
        grid = np.full((600, 800), 30.0)
        geom = np.array([sh.box(x + 0.25, y - 1.75, x + 1.25, y - 0.25)])
        base, relief, cover = ground(geom, grid, tile)
        self.assertEqual((base[0], relief[0], cover[0]), (30, 0, 1))
        grid[0, 0] = np.nan
        base, _, cover = ground(geom, grid, tile)
        self.assertTrue(np.isnan(base[0]))
        self.assertLess(cover[0], 1)
        with self.assertRaises(ValueError):
            ground(np.array([sh.box(x, y - 1, x + 1, y)]), grid, tile)
        check_overlaps(geom, [sh.box(x + 1.25, y - 1, x + 3, y)])
        with self.assertRaises(ValueError):
            check_overlaps(geom, [sh.box(x + 1, y - 1, x + 3, y)])

    def test_empty_core_preserves_row_and_class_counts(self):
        footprints = np.array([sh.box(0, 0, 1, 3), sh.box(3, 0, 5, 3)])
        core = sh.buffer(footprints, -0.5, join_style="mitre")
        self.assertTrue(core[0].is_empty)
        obs = SimpleNamespace(
            x=[0.4, 4],
            y=[1, 1],
            z=[6, 9],
            classification=np.array([2, 6]),
            withheld=[0, 0],
        )
        data, classes, dropped = samples(np.concatenate([footprints, core]), [obs])
        self.assertEqual(data.point_count.tolist(), [1, 1, 0, 1])
        self.assertEqual(data.ground_fraction.iloc[0], 1)
        self.assertTrue(np.isnan(data.ground_fraction.iloc[2]))
        self.assertEqual(classes, {2: 1, 6: 1})
        self.assertEqual(dropped, 0)


class TestHeights(unittest.TestCase):
    def test_untested_and_held_are_not_validated(self):
        full = pd.DataFrame(
            {
                "point_count": [100, 100, 100, 2, 100],
                "lp_roof_m": [10.0, 11.0, 12.0, 14.0, 16.0],
                "iqr_m": [1.0] * 5,
                "ground_fraction": [0.0, 0.0, 0.0, 0.0, 0.75],
            }
        )
        inner = pd.DataFrame(
            {
                "lp_roof_m": [9.0, 9.9, 12.0, 14.0, 16.0],
                "point_count": [10, 10, 9, 0, 9],
            }
        )
        data = candidates(
            full, inner, np.full(5, 25.0), np.full(5, 5.0), np.zeros(5), np.ones(5)
        )
        data["kind"] = "0"
        data["code"] = "22224"
        data["reference_m"] = np.nan
        self.assertEqual(data.screened.tolist(), [True, False, False, False, False])
        row = summarize(data).iloc[0]
        self.assertEqual(
            (
                row.buildings,
                row.held,
                row.review,
                row.untested_only,
                row.screened,
                row.n,
            ),
            (5, 1, 2, 1, 1, 0),
        )
        data["reference_m"] = 3
        with self.assertRaises(ValueError):
            summarize(data)
        with self.assertRaises(ValueError):
            components(data)

    def test_published_coverage(self):
        rows = read("docs/virtual-mesh.csv")
        data = {
            r["市区町村コード"]: r
            for r in read("docs/municipalities.csv")
            if r["都道府県"] == "静岡県"
        }
        self.assertEqual(len(rows), 32)
        self.assertEqual({r["市区町村コード"] for r in rows}, set(data))
        self.assertEqual(sum(int(r["外形総数"]) for r in rows), 2168013)
        self.assertEqual(sum(int(r["同一図郭内"]) for r in rows), 1391658)
        self.assertEqual(sum(int(r["同一図郭内"]) > 0 for r in rows), 16)
        self.assertEqual(sum(int(r["一律3m"] or 0) for r in rows), 9936)
        for r in rows:
            self.assertEqual(
                int(r["外形総数"]),
                sum(
                    int(r[k])
                    for k in (
                        "無効等",
                        "1㎡未満",
                        "境界保留",
                        "対象図郭外",
                        "同一図郭内",
                    )
                ),
            )
            if r["一律3m"]:
                self.assertEqual(
                    int(r["外形総数"]),
                    sum(
                        int(r[k])
                        for k in ("点群中央値由来", "一律3m", "その他の高さ区分")
                    ),
                )
            code = r["市区町村コード"]
            self.assertEqual(r["実測データ照合図郭"], PILOTS.get(code, ""))
            self.assertEqual(r["市町名"], data[code]["市区町村"])
            self.assertLessEqual(int(r["同取得バイト数"]), 80_000_000)
        self.assertEqual(data["22209"]["検証資料"], "shimada-review.md")
        self.assertEqual(
            sum(
                r["市区町村での屋根点群確認"] == "航空レーザ1図郭"
                for r in data.values()
            ),
            3,
        )

    def test_point_counts_metrics_and_component_balance(self):
        tiles = read("results/virtual-tiles.csv")
        self.assertEqual({r["code"]: r["tile"] for r in tiles}, PILOTS)
        self.assertEqual(sum(int(r["points"]) for r in tiles), 10685095)
        for row in tiles:
            self.assertEqual(
                sum(int(k.split("=")[1]) for k in row["class_counts"].split("|")),
                int(row["points"]),
            )
            self.assertEqual(row["url"], asset(row["tile"], "Original"))
            self.assertEqual(row["grid_url"], asset(row["tile"], "Grid"))
        heights = read("results/virtual-heights.csv")
        areas = read("results/virtual-areas.csv")
        comp = read("results/virtual-components.csv")
        for row in heights:
            code = row["code"]
            sub = [
                r for r in areas if r["code"] == code and r["source"] == row["source"]
            ]
            self.assertEqual(len(sub), 3)
            for field in (
                "buildings",
                "estimated",
                "screened",
                "untested_only",
                "review",
                "held",
                "n",
                "screened_n",
            ):
                self.assertEqual(int(row[field]), sum(int(r[field]) for r in sub))
            self.assertEqual(
                sum(
                    int(row[f]) for f in ("held", "review", "untested_only", "screened")
                ),
                int(row["buildings"]),
            )
            if row["source"] == "fixed3":
                self.assertEqual(
                    (row["buildings"], row["screened"], row["n"], row["mae_m"]),
                    ("324", "194", "0", ""),
                )
            else:
                means = {
                    r["quantity"]: float(r["mean_m"]) for r in comp if r["code"] == code
                }
                self.assertAlmostEqual(
                    means["roof_delta"] - means["base_delta"],
                    float(row["bias_m"]),
                    places=5,
                )
                if code == "total":
                    self.assertEqual((row["n"], row["screened_n"]), ("1018", "902"))
                    self.assertAlmostEqual(float(row["mae_m"]), 0.733368, places=5)


if __name__ == "__main__":
    unittest.main()
