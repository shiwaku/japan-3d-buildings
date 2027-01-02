"""Read GSI survey registers and reviewed results as separate evidence for each ID."""

import argparse
import csv
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date as calendar_date
from pathlib import Path

from municipalities import table
from source_index import ROOT, SURVEY_INDEX, inputs
from survey_tables import read_csv

AIR = "航空レーザ測量"
EAST = "37207"
OFFICES = {
    name + "地方測量部": region
    for name, region in zip(
        ["北海道", "東北", "関東", "北陸", "中部", "近畿", "中国", "四国", "九州"],
        "ABCDEFGHI",
        strict=True,
    )
}
OFFICES.update({"沖縄支所": "J", "企画部測量指導課": "K"})
FILES = {
    **{
        f"kiroku_r6_{label}.csv": (2024, kind)
        for kind, label in enumerate(("kiroku", "syuroku"))
    },
    **{
        f"{274942 + 4 * offset + kind:09}.csv": (2023 - offset, kind)
        for offset in range(5)
        for kind in range(2)
    },
}


def normalize(s):
    return unicodedata.normalize("NFKC", s).strip()


def municipalities():
    with (ROOT / "docs/municipalities.csv").open(
        encoding="utf-8-sig", newline=""
    ) as src:
        return {
            r["市区町村コード"]: (r["都道府県"], r["市区町村"])
            for r in csv.DictReader(src)
        }


def places(row, codes):
    """Use only complete prefecture + municipality tokens. Never expand a whole prefecture."""
    matched = defaultdict(set)
    for i in range(1, 11):
        pref = normalize(row[f"都道府県名{i}"])
        text = normalize(row[f"測量地域（市区町村名・範囲（市区町村））{i}"])
        for token in text.split():
            hit = re.fullmatch(r"([^\[\]\s]+)(?:\[(全域|一部)\])?", token)
            if hit and (code := codes.get((pref, hit[1]))):
                matched[code].add(hit[2] or "記載なし")
    return dict(matched)


def date(s):
    return calendar_date(*map(int, s.strip().split("/"))).isoformat()


@dataclass(frozen=True)
class Survey:
    year: int
    office: str
    number: str
    start: str
    end: str
    methods: tuple
    places: dict


def survey(row, year, kind, methods, matched):
    number = ""
    if not kind:
        region = OFFICES[normalize(row["受付地測名"])]
        number = f"R{year - 2018:02}{region}{int(row['助言番号']):04}"
    return Survey(
        year,
        normalize(row["計画機関名称"]),
        number,
        date(row["実施期間（自）"]),
        date(row["実施期間（至）"]),
        methods,
        matched,
    )


def read_records(paths, towns):
    codes = {v: k for k, v in towns.items()}
    if len(codes) != len(towns):
        raise ValueError("Ambiguous municipality names")
    records = defaultdict(dict)
    sources = []
    for name, (year, kind) in sorted(FILES.items(), key=lambda item: item[1]):
        h, *rows = read_csv(paths[name].read_bytes())
        fields = [f"測量種別{n}" for n in range(1, 11)]
        if not all(k in h for k in ["ID", *fields]) or ("助言番号" in h) != (not kind):
            raise ValueError(f"Check source type: {name}")
        bad, hits = 0, 0
        for values in rows:
            row = dict(zip(h, values, strict=False))
            methods = tuple(
                dict.fromkeys(normalize(row[f]) for f in fields if row[f].strip())
            )
            key = row["ID"].strip()
            if not key.isdecimal():
                # A few older records have a shifted/empty ID. Never guess their keys.
                if AIR in methods or EAST in places(row, codes):
                    raise ValueError(f"Unusable survey ID in {name}")
                bad += 1
                continue
            if AIR in methods:
                hits += 1
            relevant = AIR in methods or any("東かがわ" in f for f in values[:20])
            if kind in records[key]:
                if records[key][kind] is None and not relevant:
                    continue
                raise ValueError(f"Duplicate {key} in {name}")
            records[key][kind] = (
                survey(row, year, kind, methods, places(row, codes))
                if relevant
                else None
            )
        sources.append([year, ("記録", "集録")[kind], name, len(rows), bad, hits])
    return records, sources


def compare(pair):
    # Use only the side(s) explicitly listing airborne laser surveying for a city match.
    air = {kind: rec for kind, rec in pair.items() if rec and AIR in rec.methods}
    if not air:
        return air, []
    if len(pair) > len(air):
        return air, ["片方のみ航空レーザ測量"]
    if len(air) == 1:
        return air, []
    a, b = air[0], air[1]
    flags = []
    for label, different in (
        ("対象自治体", a.places.keys() != b.places.keys()),
        ("計画機関", a.office != b.office),
        ("実施期間", (a.start, a.end) != (b.start, b.end)),
        ("種別", set(a.methods) != set(b.methods)),
    ):
        if different:
            flags.append(label)
    return air, flags


def project_rows(records, towns):
    projects, east, locations = [], [], []
    by_city = defaultdict(lambda: defaultdict(set))
    for key, pair in sorted(records.items()):
        air, flags = compare(pair)
        for kind, rec in sorted(pair.items()):
            if rec and EAST in rec.places:
                east.append(
                    [
                        key,
                        ("記録", "集録")[kind],
                        rec.year,
                        rec.number,
                        rec.office,
                        rec.start,
                        rec.end,
                        "／".join(rec.methods),
                        "／".join(sorted(rec.places[EAST])),
                    ]
                )
        if not air:
            continue
        for kind, rec in air.items():
            for code, scopes in rec.places.items():
                item = by_city[code]
                item[kind].add(key)
                if not kind:
                    for scope in scopes:
                        item[scope].add(key)
                if len(rec.methods) > 1:
                    item["複合"].add(key)
        cities = set().union(*(r.places for r in air.values()))
        primary = air[0] if 0 in air else air[1]
        projects.append(
            [
                key,
                primary.number,
                *[air[k].year if k in air else "" for k in (0, 1)],
                primary.office,
                primary.start,
                primary.end,
                *[
                    ("単独" if len(air[k].methods) == 1 else "複合") if k in air else ""
                    for k in (0, 1)
                ],
                len(cities),
                "／".join(flags),
            ]
        )
    for code, area in sorted(towns.items()):
        items = by_city[code]
        all_ids = items[0] | items[1]
        locations.append(
            [
                code,
                *area,
                len(all_ids),
                len(items[0]),
                len(items[1]),
                len(items[0] & items[1]),
                *["／".join(sorted(items[k])) for k in (0, 1, "全域", "一部", "複合")],
            ]
        )
    return projects, locations, east


def run(paths, out):
    towns = municipalities()
    records, sources = read_records(paths, towns)
    projects, locations, east = project_rows(records, towns)
    out.mkdir(parents=True, exist_ok=True)
    table(
        out / "airborne-registers.csv",
        ["年度", "資料", "ファイル", "データ行", "ID要確認", "航空レーザ測量の行"],
        sources,
    )
    table(
        out / "airborne-projects.csv",
        [
            "ID",
            "記録の助言番号",
            "記録年度",
            "集録年度",
            "計画機関",
            "実施期間自",
            "実施期間至",
            "記録種別",
            "集録種別",
            "台帳該当数",
            "記録と集録の差",
        ],
        projects,
    )
    table(
        out / "municipal-airborne.csv",
        [
            "市区町村コード",
            "都道府県",
            "市区町村",
            "異なるID数",
            "記録件数",
            "集録件数",
            "両方の件数",
            "記録ID",
            "集録ID",
            "記録全域ID",
            "記録一部ID",
            "複合種別ID",
        ],
        locations,
    )
    table(
        out / "surveys_37207.csv",
        [
            "ID",
            "資料",
            "年度",
            "助言番号",
            "計画機関",
            "実施期間自",
            "実施期間至",
            "測量種別",
            "範囲",
        ],
        east,
    )
    print(
        "IDs",
        len(projects),
        "matching towns",
        sum(r[3] > 0 for r in locations),
        "links",
        sum(r[3] for r in locations),
    )
    print("ID differences", Counter(r[-1] for r in projects))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=Path("work/sources"))
    p.add_argument("--out", type=Path, default=Path("work/check"))
    p.add_argument(
        "--fetch", action="store_true", help="Fetch missing survey registers from GSI"
    )
    args = p.parse_args()
    run(inputs(args.cache, {"records"}, args.fetch, index=SURVEY_INDEX), args.out)
