"""Check GSI public-survey metadata for leads, including counterexamples near 37207."""

import argparse
import re
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import numpy as np
import shapely as sh

from airborne_records import EAST, FILES, municipalities, normalize, places
from higashikagawa_sources import pending
from municipalities import table
from source_index import SURVEY_INDEX, inputs
from survey_tables import read_csv

AIR = re.compile(r"航空(?:機)?(?:レ[ー-]ザ|LP)", re.IGNORECASE)
FIELDS = ("title", "abstract", "geographicIdentifier", "keyword")
CATEGORIES = ("empty", "skip", "broken", "no_text", "read")


def local(tag):
    return tag.rsplit("}", 1)[-1]


def parse_xml(data):
    """Only parse bounded text documents without DTDs or external entity declarations."""
    if not data.strip():
        return "empty", None
    if (
        len(data) > 3 * 1024**2
        or b"\x00" in data
        or re.search(rb"<!DOCTYPE|<!ENTITY", data, re.IGNORECASE)
    ):
        return "skip", None
    try:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp932")
        return "read", ET.fromstring(text)
    except (UnicodeError, ET.ParseError, ValueError):
        return "broken", None


def fields(root, wanted):
    result = {key: [] for key in wanted}
    for e in root.iter():
        key = local(e.tag)
        if key in result:
            result[key].append(re.sub(r"\s+", "", normalize("".join(e.itertext()))))
    return result


def boxes(tree):
    """Screen explicit JGD geographic or plane IV rectangles. Never silently sort bounds."""
    keep = set()
    invalid = 0
    for node in tree.iter():
        tag = local(node.tag)
        if tag == "EX_CoordinateBoundingBox":
            ends = ["Coordinate"] * 4
        elif tag == "EX_GeographicBoundingBox":
            ends = ["Longitude"] * 2 + ["Latitude"] * 2
        else:
            continue
        names = [
            a + "Bound" + b
            for a, b in zip(("west", "east", "south", "north"), ends, strict=True)
        ]
        values = fields(node, ["code", *names])
        try:
            (crs,) = values["code"]
            if any(len(values[n]) != 1 for n in names):
                raise ValueError("Missing corner")
            w, e, s, n = [float(values[k][0]) for k in names]
            if not (w < e and s < n and np.isfinite([w, e, s, n]).all()):
                raise ValueError("Invalid bounds")
            if ends[0] == "Coordinate" and crs == "JGD2011/4(X,Y)":
                keep.add((6672, w, s, e, n))
            elif (
                ends[0] == "Longitude"
                and crs in {"JGD2011/(B,L)", "JGD2024/(B,L)"}
                and 120 < w < e < 155
                and 20 < s < n < 47
            ):
                keep.add((6668, w, s, e, n))
            else:
                raise ValueError("Unsupported CRS")
        except ValueError:
            invalid += 1
    return sorted(keep), invalid


def link_shikoku(paths, towns):
    codes = {v: k for k, v in towns.items()}
    records = {}
    for name, (year, kind) in FILES.items():
        if kind or year < 2023:
            continue
        head, *data = read_csv(paths[name].read_bytes())
        for values in data:
            row = dict(zip(head, values, strict=False))
            if row["受付地測名"].strip() != "四国地方測量部":
                continue
            aid = f"R{year - 2018:02}H{int(row['助言番号']):04}"
            if aid in records:
                raise ValueError(f"Multiple survey records for {aid}")
            records[aid] = (row["ID"], EAST in places(row, codes))
    return records


def scan(paths, towns):
    totals, leads, regional = [], [], []
    for name, path in sorted(paths.items()):
        if not re.fullmatch(r"R0[5-7][A-K]-files\.zip", name):
            continue
        c = Counter()
        with ZipFile(path) as z:
            for entry in sorted(z.infolist(), key=lambda e: e.filename):
                f = entry.filename
                if not f.lower().endswith(".xml"):
                    continue
                if entry.file_size > 3 * 1024**2:
                    c["skip"] += 1
                    continue
                state, root = parse_xml(z.read(entry))
                if root is None:
                    c[state] += 1
                    continue
                v = fields(root, FIELDS)
                main = "|".join(v["title"] + v["abstract"])
                place = "|".join(v["geographicIdentifier"] + v["keyword"])
                full = main + "|" + place
                if not full.strip("|"):
                    c["no_text"] += 1
                    continue
                c["read"] += 1
                hit = bool(AIR.search(full))
                east = "東かがわ" in full
                c["main"] += bool(AIR.search(main))
                c["air"] += hit
                c["east"] += east
                c["both"] += east and hit
                if hit:
                    for code, (pref, city) in towns.items():
                        if pref + city in full:
                            where = (
                                "地名・キーワード"
                                if pref + city in place
                                else "表題・要約"
                            )
                            leads.append([code, pref, city, name, f, where])
                if name[3] == "H" and (hit or east):
                    rects, invalid = boxes(root) if hit else ([], 0)
                    regional.append((f, east, hit, rects, invalid))
                if east and name[3] != "H":
                    raise ValueError("Inspect additional Higashikagawa metadata")
        totals.append(
            [
                name,
                sum(c[t] for t in CATEGORIES),
                *[c[t] for t in CATEGORIES],
                c["main"],
                c["air"],
                c["east"],
                c["both"],
            ]
        )
    return totals, sorted(leads), regional


def regional_rows(items, links, frame, data):
    import pandas as pd

    shapes = {6672: frame.geometry.values, 6668: frame.geometry.to_crs(6668).values}
    points = {
        6672: frame.representative_point().values,
        6668: frame.representative_point().to_crs(6668).values,
    }
    rows = []
    groups = []
    for filename, east, hit, rects, invalid in items:
        key = filename[:8]
        project, listed = links.get(key, ("", None))
        label = "未照合" if listed is None else ("市名あり" if listed else "市名なし")
        covered = np.zeros(len(frame), dtype=bool)
        inside = covered.copy()
        for epsg, w, s, e, n in rects:
            region = sh.box(w, s, e, n)
            covered |= sh.intersects(region, shapes[epsg])
            inside |= sh.covers(region, points[epsg])
        if (inside & ~covered).any():
            raise ValueError("Representative points outside their own shapes")
        rows.append(
            [
                filename,
                project,
                label,
                int(east),
                int(hit),
                len(rects) if hit else "",
                invalid if hit else "",
                int(covered.sum()) if rects else "",
                int(inside.sum()) if rects else "",
            ]
        )
        if covered.any():
            subset = data.loc[covered].copy()
            subset["interior_point"] = inside[covered].astype(int)
            cols = [
                "pending",
                "interior_point",
                "only_R01H0059",
                "only_R02H0039",
                "both_surveys",
            ]
            counts = (
                subset.groupby(["district_code", "district"], sort=True)[cols]
                .sum()
                .reset_index()
            )
            counts.insert(0, "file", filename)
            groups.append(counts)
    if not groups:
        raise ValueError("Review unexpected change to the bounding-box matches")
    return rows, pd.concat(groups, ignore_index=True)


def run(paths, source, geometry, out):
    towns = municipalities()
    counts, leads, items = scan(paths, towns)
    links = link_shikoku(paths, towns)
    frame, data, _ = pending(source, geometry)
    region, groups = regional_rows(items, links, frame, data)
    head, *offices = read_csv(paths["office-list.csv"].read_bytes())
    if not head[0].startswith("事務所"):
        raise ValueError("Check GSI one-stop office list")
    for term in ("四国山地砂防事務所", "四国技術事務所", "香川河川国道事務所"):
        if any(term in normalize(r[0]) for r in offices):
            raise ValueError(f"Review the one-stop application route: {term}")
    out.mkdir(exist_ok=True, parents=True)
    table(
        out / "airborne-metadata.csv",
        [
            "アーカイブ",
            "XML数",
            "空",
            "読込対象外",
            "解析失敗",
            "検索欄なし",
            "検索対象",
            "表題要約に航空語",
            "地名等を含め航空語",
            "東かがわを明記",
            "両方",
        ],
        counts,
    )
    table(
        out / "municipal-airborne-leads.csv",
        ["市区町村コード", "都道府県", "市区町村", "アーカイブ", "XML", "地名の照合欄"],
        leads,
    )
    table(
        out / "metadata_37207.csv",
        [
            "XML",
            "公共測量ID",
            "記録の測量地域",
            "東かがわの文字",
            "航空語",
            "有効矩形",
            "見送り矩形",
            "外形交差",
            "代表点内",
        ],
        region,
    )
    groups.to_csv(
        out / "metadata_37207_districts.csv",
        encoding="utf-8-sig",
        index=False,
        lineterminator="\n",
    )
    print("metadata counts", np.array([r[1:] for r in counts]).sum(axis=0))
    print(
        "offices",
        len(offices),
        "leads",
        len(leads),
        "towns",
        len({r[0] for r in leads}),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=Path("work/sources"))
    p.add_argument("--out", type=Path, default=Path("work/check"))
    p.add_argument(
        "--source", type=Path, default=Path("work/higashikagawa/higashikagawa.parquet")
    )
    p.add_argument(
        "--fetch", action="store_true", help="Fetch missing indexes and metadata only"
    )
    args = p.parse_args()
    run(
        inputs(
            args.cache,
            {"records", "metadata", "onestop"},
            args.fetch,
            index=SURVEY_INDEX,
        ),
        args.source,
        inputs(args.cache, {"higashikagawa"}, args.fetch),
        args.out,
    )
