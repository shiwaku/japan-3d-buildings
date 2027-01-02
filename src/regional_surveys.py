"""Join published regional totals to the 2025 planning-area index by name and code."""

import argparse
import csv
import json
import re
import struct
import unicodedata
from collections import Counter
from pathlib import Path

from archive_check import dbf_fields
from archive_parts import directory, member
from municipal_mesh import municipal_index
from municipalities import table
from paired_inputs import sources

HEADER = (
    "市区町村コード",
    "都道府県",
    "市区町村",
    "基礎調査資料",
    "調査時期等",
    "階数",
    "高さ",
    "配布形式",
    "基礎調査の利用条件",
    "基礎調査資料URL",
    "補足URL",
    "確認した表",
    "建物棟数",
    "平均階数",
    "前回調査年",
    "前回棟数",
    "前回平均階数",
    "階数DBF行",
    "高さDBF行",
    "階数表のX",
    "階数表のハイフン",
    "高さ表のX",
    "高さ表のハイフン",
    "注意",
)
TOKYO = "https://catalog.data.metro.tokyo.lg.jp/dataset/"
FUKUOKA = "https://data.bodik.jp/dataset/400009_kisocho"
LICENSE = "https://creativecommons.org/licenses/by/4.0/deed.ja"


def catalog(files, name):
    payload = json.loads(files[name][0].read_bytes())
    pack = payload["result"]
    if not payload["success"] or pack["license_url"] != LICENSE:
        raise ValueError("Check source metadata and license")
    return pack


def tokyo_rows(files, pack, name, title):
    path, source = files["tokyo-" + name + ".csv"]
    (record,) = [r for r in pack["resources"] if r["url"] == source["source_url"]]
    if record["name"].strip() != title:
        raise ValueError(f"Review survey title: {title}")
    with path.open(encoding="cp932", newline="") as f:
        header, *rows = csv.reader(f)
    if not rows or any(len(row) != len(header) for row in rows):
        raise ValueError(f"Unexpected columns in {path}")
    return [unicodedata.normalize("NFKC", h) for h in header], rows


def by_name(header, rows, expected):
    if header[:2] != ["地域", "Area"] or len({r[0] for r in rows}) != len(rows):
        raise ValueError("Check uniqueness of Tokyo area names")
    if len(rows) != expected:
        raise ValueError("Unexpected Tokyo area count")
    return {r[0]: r[2:] for r in rows}


def check_counts(rows, published):
    values = list(rows.values())
    if len(published) != 2 or any(not v.isdecimal() for r in values for v in r):
        raise ValueError("Invalid count field")
    for i in (0, 1):
        if sum(int(r[i]) for r in values) != int(published[i][1]):
            raise ValueError("Municipal counts disagree with the regional total")


def tokyo(files, names):
    wards = catalog(files, "tokyo23.json")
    tama = catalog(files, "tokyotama.json")
    result = []
    for pack, zone, year, suffix, expected in [
        (wards, "23", 2021, "区別", 23),
        (tama, "tama", 2022, "多摩都市部市町別", 28),
        (tama, "islands", 2022, "島しょ地域町村別", 9),
    ]:
        earlier = str(year - 5)
        islands = zone == "islands"
        title = ("令和４年" if islands else "") + f"平均階数（{suffix}）"
        head, rows = tokyo_rows(files, pack, zone + "-floor", title)
        floors = by_name(head, rows, expected)
        if any(
            not re.fullmatch(r"\d+(?:\.\d+)?", v)
            for pair in floors.values()
            for v in pair
        ):
            raise ValueError("Review average floor values")
        note = "平均階数は地域の集計値"
        if islands:
            if head[2:] != ["平均階数(階)"]:
                raise ValueError("Unexpected island columns")
            if set(floors) - names.keys() != {"利島村", "御蔵島村", "青ヶ島村"}:
                raise ValueError("Review islands outside the planning area index")
            note = "棟数は未確認。島しょ9町村から対象の6町村を収録"
        else:
            if not (earlier in head[2] and str(year) in head[3]):
                raise ValueError("Check average floor years")
            if zone == "tama":
                # The district CSV labels this as a percentage. The report's page
                # 25 is in storeys; preserve the values, explicitly flag the label.
                if not all("平均階数構成比(%)" in h for h in head[2:]):
                    raise ValueError("Review changed floor-unit label")
                high = max(float(v[1]) for v in floors.values())
                if high != 2.3 or {
                    n for n, v in floors.items() if float(v[1]) == high
                } != {"武蔵野市", "多摩市"}:
                    raise ValueError("Review the values against the printed chart")
                note = "平均階数のCSV見出しは構成比(%)。報告書25頁の単位は階"
            elif not all("(階)" in h for h in head[2:]):
                raise ValueError("Check wards' average floor unit")
            h, t = tokyo_rows(files, pack, zone, f"建物棟数（{suffix}）")
            counts = by_name(h, t, expected)
            if set(counts) != set(floors) or not (
                earlier in h[2] and str(year) in h[3]
            ):
                raise ValueError("Mismatched area names or years")
            title = (
                "建物棟数（区部）"
                if zone == "23"
                else "建物棟数（多摩都市部）（多摩都市部）（全域）"
            )
            _, totals = tokyo_rows(files, pack, zone + "-all", title)
            if not all(
                y in r[0] for y, r in zip([earlier, str(year)], totals, strict=True)
            ):
                raise ValueError("Check reference years")
            check_counts(counts, totals)

        for city, value in floors.items():
            if islands and city not in names:
                continue
            old, new = ("", "") if islands else counts[city]
            result.append(
                [
                    names[city],
                    "東京都",
                    city,
                    "集計・図表",
                    year,
                    "自治体別の平均階数",
                    "棟別未確認",
                    "CSV",
                    "CC BY 4.0",
                    TOKYO + pack["name"],
                    files["tokyo-" + zone + "-floor.csv"][1]["source_url"],
                    ("平均階数" if islands else "棟数・平均階数")
                    + "（"
                    + suffix
                    + "）",
                    new,
                    value[-1],
                    "" if islands else earlier,
                    old,
                    "" if islands else value[0],
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                    note,
                ]
            )
    if {r[0] for r in result} != set(names.values()):
        raise ValueError("Review missing Tokyo municipalities")
    return result


def municipal_dbf(blob, code, city, layer):
    """Check the single area record. Never interpret a suppressed value as zero."""
    n, fields = dbf_fields(blob)
    expected = (
        [f"KAISU5{i:02d}_C" for i in (*range(1, 9), *range(11, 19), 21)]
        if layer == 1
        else [f"TAKAS1{i:02d}_C" for i in (*range(1, 12), 21)]
    )
    if n != 1 or list(fields) != ["CITY_NAME", "CITY_CD", *expected]:
        raise ValueError("Unexpected building bins or geographic unit")
    start, width = struct.unpack_from("<HH", blob, 8)
    if blob[start] != 32:
        raise ValueError("Check inactive DBF row")
    pos = start + 1
    values = []
    for j in range(len(fields)):
        size = blob[32 + 32 * j + 16]
        values.append(blob[pos : pos + size].strip().decode("utf-8"))
        pos += size
    if values[:2] != [city, code[-3:]] or pos != start + width:
        raise ValueError("DBF municipality mismatch")
    return n, values[2:].count("X"), values[2:].count("-")


def fukuoka_entries(path, total, year):
    """R6 stores a second ZIP uncompressed. Read only its directory at the end."""
    raw = path.read_bytes()
    entries = directory(raw, total)
    if year == 7:
        return entries, 0
    (nested,) = [e for e in entries if e.filename.lower().endswith(".zip")]
    if nested.compress_type != 0 or entries[-1] is not nested:
        raise ValueError("Review the nested archive")
    end = raw.rfind(b"PK\x05\x06", 0, len(raw) - 22)
    if end < 0:
        raise ValueError("Inner directory missing")
    start = total - len(raw) + end + 22 - nested.file_size
    if not nested.header_offset + 30 <= start <= nested.header_offset + 4096:
        raise ValueError("Unexpected inner ZIP offset")
    return directory(raw[: end + 22], nested.file_size), start


def fukuoka(files, names):
    pack = catalog(files, "fukuoka.json")
    result = []
    for year in (6, 7):
        path, meta = files[f"fukuoka-r{year}.part"]
        (resource,) = [r for r in pack["resources"] if r["url"] == meta["source_url"]]
        cities = re.split(r"[、\s]+", resource["description"].strip())
        size = int(resource["size"])
        if (
            int(meta["start"]) + int(meta["bytes"]) != size
            or len(cities) != 6
            or not set(cities) <= names.keys()
            or not unicodedata.normalize("NFKC", resource["name"]).startswith(
                f"令和{year}年度"
            )
        ):
            raise ValueError("Check the municipal release list")
        entries, offset = fukuoka_entries(path, size, year)
        for city in cities:
            code = names[city]
            folder = f"/{code[-3:]}_{city}/"
            local = {e.filename: e for e in entries if folder in e.filename}
            note = "階数・高さとも区域別棟数。棟別の値には使わない"
            counts = []
            if local:
                for i, label in enumerate(("階数", "高さ"), 1):
                    (item,) = [
                        e
                        for name, e in local.items()
                        if name.endswith(".dbf")
                        and label + "別棟数区域単位集計" in name
                    ]
                    prefix = item.filename[:-4]
                    if not {prefix + ".shp", prefix + ".shx"} <= local.keys():
                        raise ValueError("Missing Shapefile component")
                    part, r = files[f"fk-{code}-{i}.part"]
                    if (
                        r["source_url"] != resource["url"]
                        or int(r["start"]) != offset + item.header_offset
                    ):
                        raise ValueError("Review the DBF origin")
                    data = member(part.read_bytes(), 0, item)
                    counts.append(municipal_dbf(data, code, city, i))
                survey = [
                    "集計・図表",
                    2018 + year,
                    "区域別の階数区分",
                    "区域別の高さ区分",
                    "ZIP内SHP",
                ]
            else:
                if city != "大川市" or any(
                    city in e.filename or code[-3:] + "_" in e.filename for e in entries
                ):
                    raise ValueError(f"Review the source names for {city}")
                survey = [
                    "配布案内",
                    2018 + year,
                    "未確認",
                    "未確認",
                    "ZIPの対象市町欄",
                ]
                note = "配布説明に大川市。ZIPの目次で個別フォルダは未確認"
            result.append(
                [
                    code,
                    "福岡県",
                    city,
                    *survey,
                    "CC BY 4.0",
                    FUKUOKA,
                    resource["url"],
                    "建物利用現況（区域単位集計）" if local else "配布先の説明",
                    *[""] * 5,
                    *(
                        [counts[0][0], counts[1][0], *counts[0][1:], *counts[1][1:]]
                        if counts
                        else [""] * 6
                    ),
                    note,
                ]
            )
    return result


def aggregate(files, inventory):
    def names(pref):
        return {
            t["市区町村"]: code
            for code, t in inventory.items()
            if t["都道府県"] == pref
        }

    data = tokyo(files, names("東京都")) + fukuoka(files, names("福岡県"))
    if len({r[0] for r in data}) != len(data):
        raise ValueError("Municipality counted twice")
    return sorted(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=Path("work/sources/paired"))
    parser.add_argument("--out", type=Path, default=Path("work/check"))
    parser.add_argument(
        "--fetch",
        action="store_true",
        help="Fetch catalogues, tables and selected ZIP ranges",
    )
    args = parser.parse_args()
    data = aggregate(
        sources(args.cache, {"tokyo", "fukuoka"}, args.fetch), municipal_index()
    )
    args.out.mkdir(exist_ok=True, parents=True)
    table(args.out / "regional-surveys.csv", HEADER, data)
    print(len(data), "municipalities", Counter(r[3] for r in data))


if __name__ == "__main__":
    main()
