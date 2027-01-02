"""Offline checks for the regional tables and the small-range input reader."""

import csv
import hashlib
import struct
import sys
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZIP_STORED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from paired_inputs import FUKUOKA, acquire, sources
from regional_surveys import by_name, check_counts, fukuoka_entries, municipal_dbf


def table(path):
    with (ROOT / "docs" / path).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


class PublishedTables(unittest.TestCase):
    def test_totals_and_units(self):
        rows = table("regional-surveys.csv")
        national = {r["市区町村コード"]: r for r in table("municipalities.csv")}
        self.assertEqual(len(rows), 69)
        self.assertEqual(len({r["市区町村コード"] for r in rows}), 69)
        for row in rows:
            local = national[row["市区町村コード"]]
            self.assertNotEqual(row["基礎調査資料"], "建物ポリゴン")
            for col in list(row)[:10]:
                self.assertEqual(row[col], local[col])
        self.assertEqual(
            sum(
                bool(r["基礎調査資料URL"]) and bool(r["PLATEAU配布ページ"])
                for r in national.values()
            ),
            123,
        )
        tokyo = [r for r in rows if r["都道府県"] == "東京都"]
        wards = [r for r in tokyo if r["調査時期等"] == "2021"]
        tama = [r for r in tokyo if r["調査時期等"] == "2022" and r["建物棟数"]]
        islands = [r for r in tokyo if not r["建物棟数"]]
        self.assertEqual((len(wards), len(tama), len(islands)), (23, 28, 6))
        for group, previous, new in [
            (wards, 1681795, 1695514),
            (tama, 1039243, 1074445),
        ]:
            self.assertEqual(sum(int(r["建物棟数"]) for r in group), new)
            self.assertEqual(sum(int(r["前回棟数"]) for r in group), previous)
        self.assertTrue(all("25頁" in r["注意"] for r in tama))
        self.assertEqual(
            {r["市区町村"] for r in tama if r["平均階数"] == "2.3"},
            {"武蔵野市", "多摩市"},
        )
        self.assertTrue(all(r["平均階数"] and not r["前回棟数"] for r in islands))

    def test_one_catalog_only_and_suppressed_fields(self):
        rows = [r for r in table("regional-surveys.csv") if r["都道府県"] == "福岡県"]
        self.assertEqual(len(rows), 12)
        self.assertEqual(sum(r["調査時期等"] == "2024" for r in rows), 6)
        self.assertEqual(
            [r["市区町村"] for r in rows if not r["階数DBF行"]], ["大川市"]
        )
        verified = [r for r in rows if r["高さDBF行"] == "1" and r["階数DBF行"] == "1"]
        self.assertEqual(len(verified), 11)
        self.assertEqual(
            [
                sum(int(r[k]) for r in verified)
                for k in (
                    "階数表のX",
                    "階数表のハイフン",
                    "高さ表のX",
                    "高さ表のハイフン",
                )
            ],
            [19, 49, 17, 0],
        )

    def test_unrecognized_totals_and_duplicate_name(self):
        with self.assertRaises(ValueError):
            by_name(["地域", "Area"], [["町A", "a"], ["町A", "b"]], 2)
        check_counts({"a": ["0", "1"]}, [["x", "0"], ["y", "1"]])
        for bad in ("-", "X", "1"):
            with self.assertRaises(ValueError):
                check_counts({"a": [bad, "1"]}, [["x", "0"], ["y", "1"]])

    def test_single_dbf_record(self):
        fields = [
            "CITY_NAME",
            "CITY_CD",
            *[f"TAKAS1{i:02d}_C" for i in (*range(1, 12), 21)],
        ]
        values = ["直方市", "204", "X", "-", "0", *(["123"] * 9)]
        encoded = [v.encode() for v in values]
        head = 33 + 32 * len(fields)
        width = 1 + sum(map(len, encoded))
        data = bytearray(head)
        struct.pack_into("<IHH", data, 4, 1, head, width)
        for i, (key, raw) in enumerate(zip(fields, encoded, strict=True), 1):
            data[i * 32 : i * 32 + len(key)] = key.encode()
            data[i * 32 + 16] = len(raw)
        data[-1] = 13
        data += b" " + b"".join(encoded)
        self.assertEqual(municipal_dbf(data, "40204", "直方市", 2), (1, 1, 1))
        with self.assertRaises(ValueError):
            municipal_dbf(data, "40205", "直方市", 2)
        with self.assertRaises(ValueError):
            municipal_dbf(data, "40204", "直方市", 1)

    def test_uncompressed_nested_directory(self):
        inner = BytesIO()
        with ZipFile(inner, "w") as z:
            z.writestr("sample.dbf", b"X")
        outer = BytesIO()
        with ZipFile(outer, "w", compression=ZIP_STORED) as z:
            z.writestr("test.zip", inner.getvalue())
        with TemporaryDirectory() as temp:
            path = Path(temp, "tail.part")
            path.write_bytes(outer.getvalue())
            entries, start = fukuoka_entries(path, path.stat().st_size, 6)
            self.assertEqual(entries[0].filename, "sample.dbf")
            self.assertEqual(start, outer.getvalue().find(inner.getvalue()))


class Inputs(unittest.TestCase):
    def test_required_range_and_digest(self):
        row = {
            "filename": "test.part",
            "source_url": FUKUOKA + "test.zip",
            "start": "2",
            "bytes": "3",
            "source_bytes": "6",
            "sha256": hashlib.sha256(b"ABC").hexdigest(),
        }
        for status, span, payload, correct in [
            (200, "bytes 2-4/6", b"ABC", False),
            (206, "bytes 1-3/6", b"ABC", False),
            (206, "bytes 2-4/6", b"XYZ", False),
            (206, "bytes 2-4/6", b"ABCD", False),
            (206, "bytes 2-4/6", b"ABC", True),
        ]:
            res = BytesIO(payload)
            res.status = status
            res.headers = {"Content-Range": span}
            with (
                TemporaryDirectory() as temp,
                patch("paired_inputs.sleep"),
                patch("paired_inputs.urlopen", return_value=res) as opened,
            ):
                target = Path(temp, "test.part")
                if correct:
                    acquire(target, row)
                    self.assertEqual(target.read_bytes(), payload)
                else:
                    with self.assertRaises(ValueError):
                        acquire(target, row)
                    self.assertFalse(target.exists())
                self.assertEqual(
                    opened.call_args.args[0].get_header("Range"), "bytes=2-4"
                )

    def test_missing_or_changed_input(self):
        with TemporaryDirectory() as temp:
            index = Path(temp, "index.csv")
            index.write_text(
                "scope,filename,bytes,sha256\nfoo,../x,1,0\n", encoding="utf-8"
            )
            with self.assertRaises(ValueError):
                sources(temp, {"foo"}, index=index)
            index.write_text(
                "scope,filename,bytes,sha256\nfoo,ok.csv,1,0\n", encoding="utf-8"
            )
            Path(temp, "ok.csv").write_bytes(b"A")
            with self.assertRaises(ValueError):
                sources(temp, {"foo"}, index=index)


if __name__ == "__main__":
    unittest.main()
