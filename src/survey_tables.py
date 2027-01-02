"""Identify small-area and zone storey totals without reading individual attributes."""

import argparse
import csv
import struct
from io import StringIO
from pathlib import Path
from zipfile import ZipFile

from municipalities import table
from source_index import SURVEY_INDEX, inputs


def read_csv(data):
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp932")
    return [row for row in csv.reader(StringIO(text)) if row]


def shape_header(archive, name):
    """Only inspect the SHP and DBF headers in the pinned archive."""
    with archive.open(name) as shp:
        if struct.unpack_from("<i", shp.read(100), 32)[0] != 5:
            raise ValueError(f"Not a polygon layer: {name}")
    with archive.open(name[:-4] + ".dbf") as dbf:
        count, size, width = struct.unpack_from("<IHH", dbf.read(32), 4)
        fields = dbf.read(size - 32)
    if not count or not width or len(fields) % 32 != 1 or fields[-1] != 13:
        raise ValueError("Unexpected DBF header")
    names = [
        fields[i : i + 11].split(b"\0")[0].decode("cp932").lower()
        for i in range(0, len(fields) - 1, 32)
    ]
    return count, names


def oita_rows(data, code):
    head, *rows = read_csv(data)
    if (
        head[0] != "小地域コード"
        or head[-17] != "地下階なし_地上1階"
        or head[-9] != "地下階あり_地上1階"
        or head[-1] != "不明"
    ):
        raise ValueError(f"Review the storey totals: {code}")
    (city,) = [
        i for i, field in enumerate(head) if field in ("市町村コード", "市区町村コード")
    ]
    ids = []
    for r in rows:
        if r[0] in ("small_area_code", '""'):
            continue
        if not r[0].isdecimal() or not r[0].startswith(code) or r[city] != code:
            raise ValueError(f"Unexpected small-area code for {code}")
        ids.append(r[0])
    if not ids or len(set(ids)) != len(ids):
        raise ValueError(f"Check small-area IDs for {code}")
    return ids


def oita(paths, name):
    code = name[5:10]
    with ZipFile(paths[name], metadata_encoding="cp932") as z:
        layers = [n for n in z.namelist() if n.lower().endswith(".shp")]
        by_floor = [n for n in layers if "階数" in n]
        if code == "44205":
            if (
                len(layers) != 2
                or by_floor
                or any("国勢調査小地域図" not in n for n in layers)
            ):
                raise ValueError("Review Saiki layers")
            return [code, name, len(layers), "階数図層なし", "", "", ""]
        (layer,) = by_floor
        count, columns = shape_header(z, layer)
        expected = [f"b_flr_{n}" for n in (*range(501, 509), *range(511, 519), 521)]
        if columns[0] != "small_area" or columns[-17:] != expected:
            raise ValueError(f"Review small-area storey fields for {code}")
    ids = oita_rows(paths[name[:-4] + ".csv"].read_bytes(), code)
    return [code, name, len(layers), "小地域", count, len(ids), len(set(ids))]


ZONE_FIELDS = [
    "shicode",
    "shi",
    "city_name",
    "zcode",
    "nendo",
    "kname",
    *[f"item{i:03}" for i in range(1, 10)],
    "secret1",
]


def kanagawa(paths, name):
    code = name[:5]
    if name.endswith(".zip"):
        with ZipFile(paths[name], metadata_encoding="cp932") as z:
            (layer,) = [n for n in z.namelist() if n.endswith(".shp")]
            (csv_name,) = [n for n in z.namelist() if n.endswith(".csv")]
            count, columns = shape_header(z, layer)
            if columns != ZONE_FIELDS:
                raise ValueError("Check Kanagawa zone fields")
            head, *rows = read_csv(z.read(csv_name))
        layers = 1
    else:
        layers, count = "", ""
        head, *rows = read_csv(paths[name].read_bytes())
    labels = [c.lower() for c in head]
    if labels != ["fid", *ZONE_FIELDS] and not (
        len(labels) == 17
        and labels[4:6] == ["小ゾーンコード", "調査年度"]
        and labels[7] == "地上1階(棟)"
        and labels[-2:] == ["不明", "秘匿処理"]
    ):
        raise ValueError("Unexpected Kanagawa CSV header")
    if not rows or any(
        r[1] != code[-3:] or r[5] not in ("2020", "R02") or not r[4].isdecimal()
        for r in rows
    ):
        raise ValueError(f"Check survey year and zone codes for {code}")
    return [code, name, layers, "小ゾーン", count, len(rows), len({r[4] for r in rows})]


def run(paths, out):
    rows = []
    for name in sorted(paths):
        if name.startswith("oita-"):
            if name.endswith(".zip"):
                rows.append(oita(paths, name))
        else:
            rows.append(kanagawa(paths, name))
    out.mkdir(exist_ok=True, parents=True)
    table(
        out / "survey-table-checks.csv",
        [
            "市区町村コード",
            "確認ファイル",
            "SHP層数",
            "階数の単位",
            "階数DBFレコード数",
            "階数CSVデータ行数",
            "異なる地域コード数",
        ],
        rows,
    )
    return rows


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=Path("work/sources"))
    p.add_argument("--out", type=Path, default=Path("work/check"))
    p.add_argument(
        "--fetch", action="store_true", help="Fetch missing zone tables and archives"
    )
    args = p.parse_args()
    run(
        inputs(args.cache, {"oita", "kanagawa"}, args.fetch, index=SURVEY_INDEX),
        args.out,
    )
