"""Rebuild a dated municipal availability index from public tables, without network access."""

import argparse
import csv
import re
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlsplit

from lxml import html

ROOT = Path(__file__).resolve().parents[1]
TOKYO = ("東京都", "東京都23区")
# Values describe the local experiments. A prefecture-wide lead is a separate field.
PILOTS = {
    "07202": ("未調査", "未調査", "archive-review.md"),
    "13101": ("23区LASの一部", "LAS地盤分類", "reproduce.md"),
    "13104": ("23区LASの一部", "LAS地盤分類", "reproduce.md"),
    "20214": ("原点群未調査", "未調査", "survey-transfer.md"),
    "22209": ("航空レーザ7図郭", "0.5m格子", "shimada-review.md"),
    "37201": ("未調査", "PLATEAU地形TIN", "reproduce.md"),
    "37207": ("公開未確認", "Mapterhorn z16", "higashikagawa-review.md"),
    "40220": ("原点群未調査", "未調査", "survey-transfer.md"),
}


def address(value):
    if urlsplit(value).scheme not in ("http", "https"):
        raise ValueError(f"Unexpected source address: {value!r}")
    return value


def official_rows(folder):
    import xlrd

    codes = defaultdict(set)
    # Read the published JS constants as text; never execute the file.
    source = (folder / "muni.js").read_text(encoding="utf8")
    for pref, code, city in re.findall(r"'[0-9]+,([^,]+),([0-9]+),([^']+)'", source):
        codes[pref, city].add(code.zfill(5))
    # 04423 was the former town. The current city code is 04216.
    codes["宮城県", "富谷市"].discard("04423")
    areas = defaultdict(list)
    with xlrd.open_workbook(folder / "001756762.xls", on_demand=True) as book:
        sheet = book.sheet_by_name("都市計画区域、市街化区域、用途地域")
        if "市町村名" not in sheet.cell_value(2, 3):
            raise ValueError("Check the columns of the 2025 MLIT table")
        for row in range(3, sheet.nrows):
            pref, area, _, name = sheet.row_values(row)[:4]
            if name:
                city = re.sub(r"\s", "", name)
                if not pref or not area or len(codes[pref, city]) != 1:
                    raise ValueError(
                        f"Ambiguous municipality at row {row + 1}: {pref} {city}"
                    )
                areas[pref, city].append(area.strip())
    if Counter(city[-1] for _, city in areas) != {
        "市": 786,
        "町": 529,
        "村": 36,
        "区": 23,
    }:
        raise ValueError("Check the scope and vintage of the planning-area table")
    unique = {(pref, a) for (pref, _), ls in areas.items() for a in ls}
    if len(unique) != 997 or sum(map(len, areas.values())) != 1528:
        raise ValueError("Unexpected count of planning areas or memberships")
    return {
        key: (next(iter(codes[key])), "／".join(sorted(set(v))))
        for key, v in areas.items()
    }


def portal(path):
    tree = html.fromstring(path.read_text(encoding="utf8"))
    entries = {}
    for link in tree.xpath('//dl/dd/ul/li/a[contains(@href,"geospatial.jp")]'):
        pref = (
            link.xpath("ancestor::dd[1]/preceding-sibling::dt[1]")[0]
            .text_content()
            .strip()
        )
        key = (pref, link.text_content().strip())
        url = address(link.get("href"))
        if key in entries or not re.search(r"-20\d\d$", url):
            raise ValueError(f"Check the PLATEAU catalog entry for {key}")
        entries[key] = url
    return entries


def lookup(key, code, entries):
    if key in entries:
        link = entries[key]
        if f"-{code}-" not in link:
            raise ValueError(f"Check the PLATEAU code for {key}")
        return "市区町村名一致", link[-4:], link
    if "13101" <= code <= "13123" and key[0] == "東京都":
        link = entries[TOKYO]
        return "東京23区一括", link[-4:], link
    return "掲載名未確認", "", ""


def workbook_sources(areas, entries):
    from openpyxl import load_workbook

    book = load_workbook(ROOT / "docs/全国3D建物_公開データ調査.xlsx", data_only=True)
    local, cloud = {}, {}
    try:
        saved = {
            (p, n)
            for _, p, n, *_ in book["PLATEAU掲載名"].iter_rows(
                min_row=8, values_only=True
            )
        }
        if saved != set(entries):
            raise ValueError(
                "The PLATEAU list changed. Compare with the original survey before publishing."
            )
        for row in book["基礎調査"].iter_rows(min_row=8):
            key = tuple(c.value for c in row[1:3])
            if key not in areas:
                continue
            if key in local:
                raise ValueError(f"Multiple sources for {key}")
            local[key] = [
                row[4].value,
                row[3].value,
                *[c.value for c in row[6:10]],
                address(row[13].hyperlink.target),
            ]
        for row in book["点群"].iter_rows(min_row=8):
            pref = row[1].value
            if pref in cloud:
                raise ValueError(f"Multiple sources for {pref}")
            cloud[pref] = [c.value for c in row[1:8]] + [
                address(c.hyperlink.target) if c.hyperlink else "" for c in row[8:10]
            ]
    finally:
        book.close()
    return local, cloud


def table(path, header, records):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(header)
        for record in records:
            if len(record) != len(header) or any(
                str(x).startswith(("=", "@", "+", "-")) for x in record
            ):
                raise ValueError("Unexpected field in source row")
            writer.writerow(record)


def apply_followup(areas, local, path):
    """Reconcile checked source pages with the existing workbook, by code and name."""
    seen = set()
    with path.open(encoding="utf-8-sig", newline="") as source:
        for row in csv.DictReader(source):
            key = row["都道府県"], row["市区町村"]
            code = row["市区町村コード"]
            if key not in areas or areas[key][0] != code or code in seen:
                raise ValueError(f"Check the follow-up for {code}")
            seen.add(code)
            if row["補足URL"]:
                address(row["補足URL"])
            url = address(row["基礎調査資料URL"])
            # Shizuoka's referral page complements the city's existing building file.
            if code == "22209":
                if row["補足URL"] != local[key][-1]:
                    raise ValueError("Review the independent Shimada source")
                continue
            local[key] = [
                row[name]
                for name in (
                    "基礎調査資料",
                    "調査時期等",
                    "階数",
                    "高さ",
                    "配布形式",
                    "基礎調査の利用条件",
                )
            ] + [url]
    return len(seen)


def shizuoka_checks(areas, path):
    checks = {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            code = row["市区町村コード"]
            key = ("静岡県", row["市町名"])
            if code in checks or key not in areas or areas[key][0] != code:
                raise ValueError(f"Unexpected Shizuoka municipality {code}")
            if row["実測データ照合図郭"]:
                status = ("航空レーザ1図郭", "0.5m格子")
            elif int(row["同一図郭内"]) > 0:
                status = ("2021年分の配布図郭のみ照合", "2021年分の配布図郭のみ照合")
            else:
                status = ("2021年分で該当図郭なし", "2021年分で該当図郭なし")
            checks[code] = (*status, "virtual-shizuoka.md")
    if set(checks) != {v[0] for k, v in areas.items() if k[0] == "静岡県"}:
        raise ValueError("Incomplete Shizuoka table")
    return checks


def generate(folder, out):
    areas = official_rows(folder)
    entries = portal(folder / "plateau.html")
    local, cloud = workbook_sources(areas, entries)
    with (ROOT / "docs/building-polygon-inventory.csv").open(
        encoding="utf-8-sig", newline=""
    ) as f:
        polygons = {r["市区町村コード"]: r for r in csv.DictReader(f)}
    if len(local) != 170 or len(cloud) != 20:
        raise ValueError("Review the original workbook")
    reviewed = apply_followup(areas, local, ROOT / "docs/survey-followup.csv")
    archives = apply_followup(areas, local, ROOT / "docs/archive-checks.csv")
    if len(polygons) != 19 or len(local) != 214 or reviewed != 58 or archives != 47:
        raise ValueError("Reconcile the new inventory with its source tables")
    regional = apply_followup(areas, local, ROOT / "docs/regional-surveys.csv")
    if regional != 69 or len(local) != 283:
        raise ValueError("Recheck the Tokyo and Fukuoka additions")
    # The previous Shimada seven-sheet study remains the main record for 22209.
    pilots = {**shizuoka_checks(areas, ROOT / "docs/virtual-mesh.csv"), **PILOTS}
    with (ROOT / "results/kagawa_candidates.csv").open(
        encoding="utf-8-sig", newline=""
    ) as f:
        source_years = {
            r["市町番号"]: r["調査年"] for r in csv.DictReader(f) if r["市町番号"]
        }
    rows = []
    for key, (code, zones) in sorted(areas.items(), key=lambda item: item[1][0]):
        pref, city = key
        match, year, link = lookup(key, code, entries)
        survey = local.get(key, ["未調査", "", "", "", "", "", ""]).copy()
        if code in polygons:
            p = polygons[code]
            if (p["都道府県"], p["市町名"]) != key or key not in local:
                raise ValueError(f"Check the source code for {city}")
            survey[0] = "建物ポリゴン"
            survey[2:4] = [p["階数"], p["高さ"]]
            survey[-1] = address(p["配布ページ"])
            if code in source_years:
                survey[1] = source_years[code]
            elif code == "37201":
                survey[1] = "2022"
            if code == "22209":
                survey[4] = "ZIP内SHP"
        level = "資料あり" if pref in cloud else "記録なし"
        pilot = pilots.get(code, ("未調査", "未調査", ""))
        rows.append(
            [code, pref, city, zones, match, year, link, *survey, level, *pilot]
        )
    if len({r[0] for r in rows}) != len(areas):
        raise ValueError("Municipality codes are not unique")
    found = {r[0] for r in rows if r[7] == "建物ポリゴン"}
    if found != set(polygons):
        raise ValueError("Unmatched polygon inventory")
    out.mkdir(exist_ok=True, parents=True)
    table(
        out / "municipalities.csv",
        [
            "市区町村コード",
            "都道府県",
            "市区町村",
            "都市計画区域",
            "PLATEAU掲載",
            "リンク末尾の年",
            "PLATEAU配布ページ",
            "基礎調査資料",
            "調査時期等",
            "階数",
            "高さ",
            "配布形式",
            "基礎調査の利用条件",
            "基礎調査資料URL",
            "一次調査の都道府県別点群資料",
            "市区町村での屋根点群確認",
            "市区町村での地盤確認",
            "検証資料",
        ],
        rows,
    )
    table(
        out / "point-cloud-sources.csv",
        [
            "都道府県",
            "対象範囲",
            "区分",
            "屋根・表層",
            "地盤",
            "利用条件",
            "確認事項",
            "資料URL",
            "補足URL",
        ],
        cloud.values(),
    )
    print(
        "Municipalities",
        len(rows),
        "Direct survey leads",
        len(local),
        "Prefectural leads",
        len(cloud),
    )
    print(Counter(r[4] for r in rows))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path("work/national"))
    parser.add_argument("--out", type=Path, default=Path("work/check"))
    args = parser.parse_args()
    generate(args.input, args.out)
