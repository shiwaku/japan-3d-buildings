"""Check municipality links, archive handling, and the Shikoku false positive offline."""

import csv
import sys
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from airborne_metadata import boxes, parse_xml
from airborne_records import AIR, Survey, compare, places, project_rows


def rows(name):
    with (ROOT / name).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def ids(s):
    return set(s.split("／")) if s else set()


class AirborneRecords(unittest.TestCase):
    def test_only_exact_name_in_correct_prefecture(self):
        row = {}
        for i in range(1, 11):
            row[f"都道府県名{i}"] = "香川県" if i == 1 else ""
            row[f"測量地域（市区町村名・範囲（市区町村））{i}"] = (
                "東かがわ市[一部]　琴平町［全域］ 高松市街 全域" if i == 1 else ""
            )
        towns = {
            ("香川県", "東かがわ市"): "37207",
            ("香川県", "琴平町"): "37403",
            ("香川県", "高松市"): "37201",
            ("他県", "琴平町"): "99999",
        }
        self.assertEqual(places(row, towns), {"37207": {"一部"}, "37403": {"全域"}})

    def test_survey_scope_changes_do_not_duplicate_ids(self):
        a = Survey(
            2020, "agency", "R02H0001", "2019", "2020", (AIR,), {"37207": {"一部"}}
        )
        b = Survey(
            2021,
            "agency",
            "",
            "2019",
            "2020",
            (AIR, "数値図化"),
            {"37207": {"記載なし"}, "37201": {"記載なし"}},
        )
        c = Survey(
            2020,
            "agency",
            "",
            "2019",
            "2020",
            ("航空レーザ測深",),
            {"37201": {"記載なし"}},
        )
        self.assertEqual(compare({0: a, 1: b})[1], ["対象自治体", "種別"])
        self.assertEqual(compare({0: a, 1: c})[1], ["片方のみ航空レーザ測量"])
        projects, towns, _ = project_rows(
            {"1": {0: a, 1: b}, "2": {0: a, 1: c}},
            {"37207": ("香川県", "東かがわ市"), "37201": ("香川県", "高松市")},
        )
        self.assertEqual(len(projects), 2)
        self.assertEqual(towns[0][3:7], [1, 0, 1, 0])
        self.assertEqual(towns[1][3:7], [2, 2, 1, 1])

    def test_airborne_index_round_trip(self):
        cities = rows("docs/municipal-airborne.csv")
        projects = {p["ID"]: p for p in rows("docs/airborne-projects.csv")}
        self.assertEqual((len(cities), len(projects)), (1374, 1565))
        self.assertEqual(sum(bool(p["記録と集録の差"]) for p in projects.values()), 19)
        self.assertEqual(sum(bool(r["記録ID"] or r["集録ID"]) for r in cities), 1302)
        self.assertEqual(sum(bool(r["集録ID"]) for r in cities), 1260)
        counts = Counter()
        for city in cities:
            a, b = ids(city["記録ID"]), ids(city["集録ID"])
            self.assertEqual(
                [len(a | b), len(a), len(b), len(a & b)],
                [
                    int(city[k])
                    for k in ("異なるID数", "記録件数", "集録件数", "両方の件数")
                ],
            )
            self.assertTrue((ids(city["記録全域ID"]) | ids(city["記録一部ID"])) <= a)
            self.assertTrue(ids(city["複合種別ID"]) <= a | b)
            self.assertTrue(all(projects[key]["記録年度"] for key in a))
            self.assertTrue(all(projects[key]["集録年度"] for key in b))
            counts.update(a | b)
        self.assertEqual((len(counts), sum(counts.values())), (1443, 4584))
        for key, p in projects.items():
            self.assertEqual(counts[key], int(p["台帳該当数"]))
        files = rows("docs/airborne-registers.csv")
        self.assertEqual(sum(int(x["データ行"]) for x in files), 52555)
        self.assertEqual(sum(int(x["航空レーザ測量の行"]) for x in files), 2805)
        self.assertEqual(
            sum(bool(p["記録年度"]) + bool(p["集録年度"]) for p in projects.values()),
            2805,
        )

    def test_higashikagawa_sources(self):
        [row] = [
            r
            for r in rows("docs/municipal-airborne.csv")
            if r["市区町村コード"] == "37207"
        ]
        self.assertEqual(ids(row["記録ID"]), {"175134", "177386", "180726"})
        self.assertEqual(row["記録ID"], row["集録ID"])
        self.assertEqual(row["複合種別ID"], "177386")
        east = rows("results/surveys_37207.csv")
        self.assertEqual(len({r["ID"] for r in east}), 18)
        self.assertEqual(
            {r["ID"] for r in east if AIR in ids(r["測量種別"])}, ids(row["記録ID"])
        )
        self.assertNotIn("198035", ids(row["記録ID"]))

    def test_metadata_safety_and_reversed_rectangle(self):
        self.assertEqual(parse_xml(b"")[0], "empty")
        self.assertEqual(parse_xml(b"<!DOCTYPE a><a/>")[0], "skip")
        self.assertEqual(parse_xml(b"<a>")[0], "broken")
        rect = """<EX_CoordinateBoundingBox><code>JGD2011 / 4(X,Y)</code>
        <westBoundCoordinate>60000</westBoundCoordinate><eastBoundCoordinate>74000</eastBoundCoordinate>
        <northBoundCoordinate>150000</northBoundCoordinate><southBoundCoordinate>139500</southBoundCoordinate>
        </EX_CoordinateBoundingBox>"""
        xml = "<r>" + rect * 2 + rect.replace("60000", "80000") + "</r>"
        state, tree = parse_xml(xml.encode())
        self.assertEqual(state, "read")
        self.assertEqual(boxes(tree), ([(6672, 60000, 139500, 74000, 150000)], 1))

    def test_metadata_coverage_and_false_positive(self):
        archives = rows("docs/airborne-metadata.csv")
        self.assertEqual(len(archives), 33)
        for r in archives:
            self.assertEqual(
                sum(
                    int(r[k])
                    for k in ("空", "読込対象外", "解析失敗", "検索欄なし", "検索対象")
                ),
                int(r["XML数"]),
            )
        self.assertEqual(
            [
                sum(int(r[k]) for r in archives)
                for k in (
                    "XML数",
                    "検索対象",
                    "地名等を含め航空語",
                    "東かがわを明記",
                    "両方",
                )
            ],
            [11061, 9819, 459, 8, 0],
        )
        sources = rows("results/metadata_37207.csv")
        self.assertEqual(sum(bool(r["外形交差"]) for r in sources), 15)
        [hit] = [r for r in sources if int(r["外形交差"] or 0)]
        self.assertEqual(
            (hit["公共測量ID"], hit["記録の測量地域"]), ("221711", "市名なし")
        )
        groups = rows("results/metadata_37207_districts.csv")
        self.assertEqual(len(groups), 5)
        self.assertEqual(
            [
                sum(int(r[k]) for r in groups)
                for k in ("pending", "interior_point", "only_R02H0039")
            ],
            [307, 306, 307],
        )
        self.assertTrue(all(r["file"] == hit["XML"] for r in groups))
