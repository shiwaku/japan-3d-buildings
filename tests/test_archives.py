"""Offline tests for selective range reads and Aizuwakamatsu screening."""

import csv
import sys
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

import geopandas as gpd
import shapely as sh

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from aizu_survey import screen
from archive_parts import directory, download, member


def read(path):
    with (ROOT / path).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


class ArchiveTests(unittest.TestCase):
    def test_directory_offsets_and_truncated_members(self):
        raw = BytesIO()
        content = b"labels" * 40
        with ZipFile(raw, "w", ZIP_DEFLATED) as z:
            z.writestr("a", b"dummy")
            z.writestr("folder/building.dbf", content)
        buf = raw.getvalue()
        end = buf.index(b"PK\x01\x02")
        _, entry = directory(buf[end:], len(buf))
        piece = buf[entry.header_offset : end]
        self.assertEqual(member(piece, 0, entry), content)
        with self.assertRaises(ValueError):
            member(piece[:-1], 0, entry)
        with self.assertRaises(ValueError):
            directory(buf[end + 1 :], len(buf))
        with self.assertRaises(ValueError):
            directory(buf[end:], len(buf) + 1)

    def test_range_rejected_before_large_response_read(self):
        [row] = [
            r
            for r in read("docs/archive-inputs.csv")
            if r["filename"] == "dir-07202.part"
        ]
        with patch("archive_parts.urlopen") as net, patch("archive_parts.sleep"):
            response = net.return_value.__enter__.return_value
            for status, header in ((200, None), (206, "bytes 0-999/100000")):
                response.status = status
                response.headers = {"Content-Range": header}
                with self.assertRaises(ValueError):
                    download(row)
            response.read.assert_not_called()
            response.status = 206
            response.headers = {
                "Content-Range": f"bytes {row['start']}-{row['end']}/{row['source_bytes']}"
            }
            response.read.return_value = b"partial"
            self.assertEqual(download(row), b"partial")
            response.read.assert_called_once_with(131073)

    def test_snapshot_and_units(self):
        records = read("docs/archive-inputs.csv")
        self.assertEqual(len({r["filename"] for r in records}), 87)
        self.assertEqual(sum(int(r["bytes"]) for r in records), 15438602)
        for r in records:
            self.assertEqual(int(r["end"]) - int(r["start"]) + 1, int(r["bytes"]))
            self.assertLess(int(r["end"]), int(r["source_bytes"]))
            self.assertRegex(r["sha256"], "^[a-f0-9]{64}$")
            if r["filename"].endswith(".part"):
                self.assertLess(int(r["bytes"]), int(r["source_bytes"]))
        areas = read("docs/archive-checks.csv")
        self.assertEqual(len(areas), 47)
        registry = {r["市区町村コード"]: r for r in read("docs/municipalities.csv")}
        self.assertEqual(
            sum(r["基礎調査資料"] == "建物ポリゴン" for r in registry.values()), 19
        )
        for r in areas:
            town = registry[r["市区町村コード"]]
            for key in ("市区町村", "基礎調査資料", "階数", "高さ", "基礎調査資料URL"):
                self.assertEqual(town[key], r[key])
        yama = [r for r in areas if r["都道府県"] == "山口県"]
        self.assertEqual(len(yama), 17)
        for field in ("階数DBFレコード数", "高さDBFレコード数"):
            self.assertEqual(sum(int(r[field]) for r in yama), 3861)
        nara = [r for r in areas if r["都道府県"] == "奈良県"]
        self.assertEqual(len(nara), 28)
        self.assertEqual(sum(int(r["C0402を含むパス数"]) for r in nara), 12)
        self.assertEqual(sum(int(r["C0401を含むパス数"]) for r in nara), 0)

    def test_duplicate_containment_and_invalid_floor(self):
        box = sh.box(20, 0, 23, 2)
        g = gpd.GeoDataFrame(
            {"KAISU": [1, 2, 2, 1, 2015, 2, 16, 1]},
            geometry=[
                box,
                sh.reverse(box),
                sh.box(0, 0, 10, 10),
                sh.box(0, 0, 1, 2),
                sh.box(12, 0, 14, 2),
                sh.box(14, 0, 16, 2),
                sh.box(30, 0, 34, 2),
                sh.box(35, 0, 35.1, 0.1),
            ],
            crs=2451,
        )
        counts, n = screen(g)
        self.assertEqual(n, 1)
        for key, expected in {
            "duplicate": 2,
            "invalid_storeys": 1,
            "overlap": 2,
            "candidate": 1,
            "review_16_plus": 1,
            "under_1m2": 1,
        }.items():
            self.assertEqual(counts[key].sum(), expected)
        self.assertTrue(
            counts.loc[counts.candidate.eq(0), "kagawa_rule_if_candidate_m"]
            .isna()
            .all()
        )

    def test_screen_reconciles(self):
        totals = read("results/storeys_07202.csv")
        cols = [
            "invalid",
            "duplicate",
            "under_1m2",
            "invalid_storeys",
            "review_16_plus",
            "overlap",
            "candidate",
        ]
        for row in totals:
            self.assertEqual(int(row["inputs"]), sum(int(row[k]) for k in cols))
        self.assertEqual(
            [sum(int(row[k]) for row in totals) for k in ["inputs", *cols]],
            [48586, 1, 52, 19, 1, 2, 4, 48507],
        )
        [bad] = [r for r in totals if r["storeys"] == "2015"]
        self.assertEqual(bad["kagawa_rule_if_candidate_m"], "")
