"""Offline tests for municipal building surveys and point-derived reference heights."""

import csv
import sys
import unittest
from io import BytesIO
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from chino_survey import placemarks, record
from survey_tables import oita_rows
from survey_transfer import classify


def read(name):
    with (ROOT / name).open(encoding="utf-8-sig", newline="") as src:
        return list(csv.DictReader(src))


def mark(floors, height):
    row = ["建物", "主用途", "住宅", "地上階数", str(floors), "地下階数", "0"]
    data = "".join(f"<td>{v}</td>" for v in row)
    return f"""<kml xmlns="http://www.opengis.net/kml/2.2" xsi:schemaLocation="local">
    <Placemark><description><![CDATA[{data}]]></description><Polygon><extrude>1</extrude>
    <altitudeMode>relativeToGround</altitudeMode><outerBoundaryIs><LinearRing>
    <coordinates>0,0,{height} 1,0,{height} 1,1,{height} 0,0,{height}</coordinates>
    </LinearRing></outerBoundaryIs></Polygon></Placemark></kml>""".encode()


class SurveyFiles(unittest.TestCase):
    def test_kml_display_height_checked_including_zero(self):
        for n in (0, 2):
            (item,) = placemarks(BytesIO(mark(n, 3 * n)))
            floors, basement, shape = record(item)
            self.assertEqual((floors, basement, shape.area), (n, 0, 0.5))
        with self.assertRaises(ValueError):
            record(next(placemarks(BytesIO(mark(1, 7)))))

    def test_exclusions_and_boundary_values(self):
        pairs = pd.DataFrame(
            {
                "geom_ok": [True] * 8,
                "duplicate": False,
                "tiny": False,
                "mutual": True,
                "other_iou": 0.49,
                "ref_h_m": 3.0,
                "height_type": ["2", "0", "2", "2", "2", "2", "2", "2"],
                "iou": [0.8, 1, 0.799, 1, None, 0.95, 1, 0.95],
            }
        )
        pairs.loc[3, "other_iou"] = 0.50
        pairs.loc[5, "geom_ok"] = False
        pairs.loc[6, "duplicate"] = True
        pairs.loc[7, "tiny"] = True
        self.assertEqual(
            classify(pairs).tolist(),
            [
                "eligible",
                "uniform_3m",
                "weak_or_ambiguous",
                "weak_or_ambiguous",
                "no_overlap",
                "invalid",
                "duplicate",
                "under_1m2",
            ],
        )

    def test_small_area_codes_do_not_count_as_buildings(self):
        head = [
            "小地域コード",
            "市区町村コード",
            "地下階なし_地上1階",
            *(["a"] * 7),
            "地下階あり_地上1階",
            *(["b"] * 7),
            "不明",
        ]
        r = "44201001,44201" + ",0" * 17
        raw = ",".join(head) + "\nsmall_area_code,city_code\n" + r + "\n"
        self.assertEqual(oita_rows(raw.encode("cp932"), "44201"), ["44201001"])
        for bad in (raw + r, raw.replace("44201001", "44202001")):
            with self.assertRaises(ValueError):
                oita_rows(bad.encode(), "44201")

    def test_source_review(self):
        files = read("docs/survey-inputs.csv")
        self.assertEqual(len(files), 91)
        self.assertEqual(len({r["filename"] for r in files}), len(files))
        for row in files:
            self.assertTrue(row["source_url"].startswith("https://"))
            self.assertRegex(row["sha256"], "^[a-f0-9]{64}$")
            self.assertGreater(int(row["bytes"]), 0)
        checked = read("docs/survey-followup.csv")
        towns = {r["市区町村コード"]: r for r in read("docs/municipalities.csv")}
        self.assertEqual(len({r["市区町村コード"] for r in checked}), 58)
        for r in checked:
            k = r["市区町村コード"]
            self.assertEqual(
                towns[k]["基礎調査資料URL"],
                r["補足URL" if k == "22209" else "基礎調査資料URL"],
            )
        self.assertEqual(
            sum(
                bool(r["PLATEAU配布ページ"] and r["基礎調査資料URL"])
                for r in towns.values()
            ),
            123,
        )
        zones = read("docs/survey-table-checks.csv")
        self.assertEqual(len(zones), 20)
        self.assertEqual(len({r["市区町村コード"] for r in zones}), 19)
        for r in zones:
            self.assertNotEqual(
                towns[r["市区町村コード"]]["基礎調査資料"], "建物ポリゴン"
            )

    def test_transfer_sizes_and_metrics(self):
        coverage = read("results/survey_transfer_coverage.csv")
        bins = read("results/survey_transfer_sizes.csv")
        metrics = read("results/survey_transfer_metrics.csv")
        self.assertEqual(len(coverage), 4)
        for r in coverage:
            keys = ("city_code", "survey_year", "input_group")
            group = [v for v in bins if all(v[k] == r[k] for k in keys)]
            self.assertEqual(len(group), 3)
            self.assertEqual(sum(int(v["inputs"]) for v in group), int(r["total"]))
            cols = (
                "invalid",
                "duplicate",
                "under_1m2",
                "no_overlap",
                "weak_or_ambiguous",
                "uniform_3m",
                "eligible",
            )
            self.assertEqual(sum(int(r[k]) for k in cols), int(r["total"]))
            self.assertEqual(
                int(r["reference_shape_survey"])
                + int(r["reference_shape_basic_or_public"]),
                int(r["eligible"]),
            )
            for key in (
                "eligible",
                "eligible_iou_ge_095",
                "reference_shape_survey",
                "point_based_at_2m",
            ):
                self.assertEqual(sum(int(v[key]) for v in group), int(r[key]))
            if r["input_group"] == "zero_storeys":
                self.assertEqual(
                    (r["total"], r["eligible"], r["eligible_iou_ge_095"]),
                    ("32296", "22626", "1294"),
                )
                self.assertEqual(
                    sum(int(v["eligible_iou_ge_090"]) for v in group), 9275
                )
                continue
            grp = [
                v
                for v in metrics
                if v["city_code"] == r["city_code"]
                and v["survey_year"] == r["survey_year"]
            ]
            for name, method in (("all", "takamatsu_median"), ("one", "kagawa_rule")):
                scores = [s for s in grp if s["group"] == name]
                self.assertEqual(len(scores), 3)
                self.assertEqual(
                    min(scores, key=lambda item: float(item["mae_m"]))["method"], method
                )
                if name == "all":
                    self.assertEqual({s["n"] for s in scores}, {r["eligible"]})
            for method in {s["method"] for s in grp}:
                parts = [
                    s
                    for s in grp
                    if s["method"] == method
                    and s["group"] in ("one", "two", "three_plus")
                ]
                self.assertEqual(sum(int(s["n"]) for s in parts), int(r["eligible"]))
                weighted = sum(int(s["n"]) * float(s["mae_m"]) for s in parts) / int(
                    r["eligible"]
                )
                [total] = [
                    s for s in grp if s["method"] == method and s["group"] == "all"
                ]
                self.assertAlmostEqual(weighted, float(total["mae_m"]), places=5)
