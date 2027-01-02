"""Read the building-related entries in 47 municipal distribution archives."""

import argparse
import struct
from pathlib import Path

from archive_parts import aizu_layers, contents, member, read_parts
from municipalities import table

NARA = "https://www.pref.nara.lg.jp/n152/p039036.html"
YAMAGUCHI = "https://yamaguchi-opendata.jp/ckan/dataset/toshikeikakukisotyousa"
EHIME = (
    "https://www.city.matsuyama.ehime.jp/shisei/opendata/metadata/toshikeikakukiso.html"
)
AIZU = "https://data.data4citizen.jp/dataset/10400001"


def yama_schema(path):
    from openpyxl import load_workbook

    book = load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = book["SHP属性(FC確認)"]
        rows = [tuple(str(v) for v in r if v is not None) for r in sheet.values]
        spec = {}
        for index, number, title in [(53, "02", "建物階数"), (72, "05", "建物高さ")]:
            if title not in rows[index - 3][0] or not rows[index - 2][1].endswith(
                number + "_OP"
            ):
                raise ValueError("Review the reference sheet")
            if rows[index - 1][:2] != ("属性項目", "aza") or rows[index][1] != "字名":
                raise ValueError("Review the geographic unit")
            spec[number] = rows[index - 1][1:]
        return spec
    finally:
        book.close()


def dbf_fields(blob):
    count, head, width = struct.unpack_from("<IHH", blob, 4)
    if (
        not count
        or width < 2
        or (head - 33) % 32
        or blob[head - 1] != 13
        or len(blob) - head - count * width not in (0, 1)
    ):
        raise ValueError("Invalid DBF format")
    fields = tuple(
        blob[i : i + 11].split(b"\x00")[0].decode("cp932")
        for i in range(32, head - 1, 32)
    )
    return count, fields


def yama(parts, code, seq, schema):
    names = {e.filename for e in seq}
    shapes = [n for n in names if "C04011" in n and n.lower().endswith(".shp")]
    if len(shapes) != 5:
        raise ValueError("Review available building layers")
    years = set()
    counts = []
    for suffix, labels in schema.items():
        (entry,) = [
            e
            for e in seq
            if "C04011" in e.filename and e.filename.endswith(suffix + "_OP.dbf")
        ]
        if entry.filename[:-4] + ".shp" not in names:
            raise ValueError("Missing corresponding Shapefile")
        years.add(entry.filename.rsplit("/", 1)[-1].split("_")[1])
        file, meta = parts[f"dir-{code}-{suffix}.part"]
        raw = member(file.read_bytes(), entry.header_offset - int(meta["start"]), entry)
        count, fields = dbf_fields(raw)
        if fields[-len(labels) :] != labels:
            raise ValueError(f"Check district bin fields in {code}")
        counts.append(count)
    (year,) = years
    if year not in ("R03", "R04"):
        raise ValueError("Review survey year suffix")
    return year, counts


def audit(parts):
    schema = yama_schema(parts["dir-sheets.xlsx"][0])
    source = parts["dir-sheets.xlsx"][1]["source_url"]
    result = []
    for name, (_, meta) in sorted(parts.items()):
        code = meta["code"]
        if name != f"dir-{code}.part":
            continue
        seq = contents(parts, code)
        files = [e.filename for e in seq if not e.is_dir()]
        n0401 = sum("C0401" in n.upper() for n in files)
        n0402 = sum("C0402" in n.upper() for n in files)
        counts = ["", ""]
        if code.startswith("29"):
            if (
                n0401
                or n0402 > 1
                or not all(
                    n.startswith(code + "_") and n.lower().endswith(".zip")
                    for n in files
                )
            ):
                raise ValueError(f"Recheck municipal package {code}")
            survey = [
                "資料目次",
                "2025",
                "棟別未確認",
                "棟別未確認",
                "市町村ZIP内に項目別ZIP",
                "CC BY（一次調査）。県の注意事項参照",
                NARA,
                "https://www.pref.nara.lg.jp/documents/22673/20260326140106.pdf#page=26",
                "項目別ZIP名にC0401なし。"
                + ("C0402は大規模小売店舗等。" if n0402 else "C0402も見当たらず。"),
            ]
        elif code.startswith("35"):
            year, counts = yama(parts, code, seq, schema)
            survey = [
                "集計・図表",
                f"2022（建物ファイルは{year}）",
                "字別の階数区分",
                "字別の高さ区分",
                "ZIP内SHP・CSV",
                "CC BY",
                YAMAGUCHI,
                source,
                "公開版C04011の階数02・高さ05のDBFを公開属性定義書と照合。",
            ]
        elif code == "38201":
            if n0401 or not any("c0403" in n.lower() for n in files):
                raise ValueError("Check Matsuyama table names")
            survey = [
                "資料目次",
                "2024",
                "棟別未確認",
                "棟別未確認",
                "ZIP内SHP・CSV",
                "CC BY。市の規約参照",
                EHIME,
                "https://www.pref.ehime.jp/opendata-catalog/dataset/3174.html",
                "ファイル名にC0401なし。C0403は集計表。",
            ]
        elif code == "07202":
            data = aizu_layers(parts)
            rows, fields = dbf_fields(data["dbf"])
            if (
                "KAISU" not in fields
                or struct.unpack_from("<i", data["shp"], 32)[0] != 5
            ):
                raise ValueError("Check Aizuwakamatsu survey geometry and storeys")
            counts = [rows, ""]
            survey = [
                "建物ポリゴン",
                "基準日2015-10-01（説明資料の予定）",
                "KAISU（階数）",
                "高さの項目なし",
                "ZIP内06_data.zipのSHP",
                "CC BY",
                AIZU,
                "https://data.data4citizen.jp/dataset/10400001/resource/b8bf2a51-425f-4d58-82c9-5e0bf6a85a52",
                "建物現況のSHP・DBFを確認。08_ArcGIS.zipの同名データは別に加算しない。",
            ]
        else:
            raise ValueError(f"Review new municipality: {code}")
        result.append(
            [
                code,
                meta["prefecture"],
                meta["city"],
                *survey,
                len(files),
                n0401,
                n0402,
                *counts,
            ]
        )
    return result


def run(parts, out):
    rows = audit(parts)
    out.mkdir(exist_ok=True, parents=True)
    table(
        out / "archive-checks.csv",
        [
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
            "確認根拠",
            "外側ZIPのファイル数",
            "C0401を含むパス数",
            "C0402を含むパス数",
            "階数DBFレコード数",
            "高さDBFレコード数",
        ],
        rows,
    )
    print("Municipalities", len(rows))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=Path("work/sources"))
    p.add_argument("--out", type=Path, default=Path("work/check"))
    p.add_argument(
        "--fetch",
        action="store_true",
        help="Fetch missing byte ranges and the release schema",
    )
    args = p.parse_args()
    run(read_parts(args.cache, args.fetch), args.out)
