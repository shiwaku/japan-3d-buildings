"""Compare published footprints with indexed 2021 LP sheets, without using heights."""

import argparse
import csv
import json
from collections import Counter
from pathlib import Path
from time import sleep

import duckdb
import numpy as np
import shapely as sh
from pyproj import Transformer

from paired_inputs import FLAT, sources
from source_index import ROOT
from virtual_index import HEADER as LAYERS_HEADER
from virtual_index import inventories, sheet, write_csv

BATCH = 4096
SHEET_BUDGET = 80_000_000
MARGIN = 0.25
PROJECTION = Transformer.from_crs(6668, 6676, always_xy=True)
CITY_DIVISIONS = {
    "22100": {"22101", "22102", "22103"},
    "22130": {str(i) for i in range(22131, 22138)},  # FY2023, before ward consolidation
}
PILOTS = {"22214": "08OD2464", "22224": "08OD5097", "22461": "08OC3609"}
CHECK_QUALITY = {"22212", "22214", "22224", "22424", "22461"}
HEADER = (
    "市区町村コード",
    "市町名",
    "PLATEAU年度",
    "外形総数",
    "無効等",
    "1㎡未満",
    "境界保留",
    "対象図郭外",
    "同一図郭内",
    "対応図郭数",
    "予算内最多図郭",
    "同外形数",
    "同取得バイト数",
    "点群中央値由来",
    "一律3m",
    "その他の高さ区分",
    "実測データ照合図郭",
)


def connect():
    return duckdb.connect(":memory:", config={"threads": 1, "memory_limit": "144MB"})


def municipalities():
    with (ROOT / "docs/municipalities.csv").open(encoding="utf-8-sig", newline="") as f:
        rows = [r for r in csv.DictReader(f) if r["都道府県"] == "静岡県"]
    out = {r["市区町村コード"]: (r["市区町村"], r["PLATEAU配布ページ"]) for r in rows}
    if len(rows) != 32 or len(out) != len(rows):
        raise ValueError("Check the scope of the Shizuoka inventory")
    return out


def metadata(files, code, city, link):
    path, record = files[code + "-item.json"]
    item = json.loads(path.read_bytes())
    collection, item_index = files["flateau-cities.json"]
    catalog = json.loads(collection.read_bytes())
    p = item["properties"]
    if (
        item_index["source_url"] != FLAT + "collection.json"
        or record["source_url"]
        not in {r["href"] for r in catalog["links"] if r["rel"] == "item"}
        or p["plateau:jis_code"] != code
        or p["plateau:fiscal_year"] != 2023
        or p["plateau:area_ja"] != "静岡県_" + city
        or link.split("/")[-1] != p["plateau:dataset_id"]
    ):
        raise ValueError(f"Check STAC item {code}")
    rows = p["plateau:building_count"]
    for kind, table in [
        ("lod0", "building_lod0"),
        ("quality", "building_data_quality"),
    ]:
        if kind == "quality" and code not in CHECK_QUALITY:
            continue
        _, desc = files[f"{code}-{kind}.parquet"]
        a = item["assets"][table]
        if (
            a["href"] != desc["source_url"]
            or a["file:size"] != int(desc["bytes"])
            or a["table:row_count"] != rows
            or (kind == "lod0" and a["proj:code"] != "EPSG:6668")
        ):
            raise ValueError(f"Check STAC asset {code} {table}")
    return rows


def validate_data(db, path, code, total):
    raw = db.execute(
        "SELECT value FROM parquet_kv_metadata(?) WHERE key='geo'", [str(path)]
    ).fetchone()
    geo = json.loads(raw[0])
    column = geo["columns"]["GEOM"]
    if (
        geo["primary_column"] != "GEOM"
        or column["crs"]["id"] != {"authority": "EPSG", "code": 6668}
        or not set(column["geometry_types"]) <= {"Polygon", "MultiPolygon"}
    ):
        raise ValueError(f"Unexpected geometry metadata: {path}")
    rows = db.execute(
        """SELECT city_code, count(*), count(DISTINCT gml_id),
        count(*) FILTER (WHERE prefecture_code IS DISTINCT FROM '22' OR
          source_filename IS NULL OR gml_id = '') FROM read_parquet(?) GROUP BY city_code""",
        [str(path)],
    ).fetchall()
    if (
        {r[0] for r in rows} != CITY_DIVISIONS.get(code, {code})
        or sum(r[1] for r in rows) != total
        or any(r[1] != r[2] or r[3] for r in rows)
    ):
        raise ValueError(f"Unexpected city code, duplicate or missing feature: {code}")


def quality_summary(db, path, quality_path, total):
    groups = db.execute(
        """SELECT q.lod1_height_type_code, q.lod1_height_type,
        count(*), count(distinct l.gml_id),
        count(*) FILTER (WHERE q.lod1_height_type_code='0' AND
        (l.cal_height_m IS NULL OR abs(l.cal_height_m - 3) > 0.001))
        FROM read_parquet(?) l JOIN read_parquet(?) q
        USING (city_code, gml_id, source_filename) GROUP BY 1, 2""",
        [str(path), str(quality_path)],
    ).fetchall()
    quality_count = db.execute(
        "SELECT count(*),count(distinct gml_id) FROM read_parquet(?)",
        [str(quality_path)],
    ).fetchone()
    names = {"2": "点群から取得_中央値", "0": "取得不可のため一律値（3m）"}
    if (
        quality_count != (total, total)
        or sum(g[2] for g in groups) != total
        or any(
            n != ids or bad or (key in names and names[key] != label)
            for key, label, n, ids, bad in groups
        )
    ):
        raise ValueError("Unmatched footprint/quality data or inconsistent height type")
    counts = Counter()
    for key, _, n, _, _ in groups:
        counts[key] += n
    return counts["2"], counts["0"], total - counts["2"] - counts["0"]


def project(wkb):
    return sh.transform(
        sh.from_wkb([bytes(x) if x else None for x in wkb]),
        lambda p: np.column_stack(PROJECTION.transform(*p.T)),
    )


def classify(geometries):
    """Return a sheet or an exclusion reason for every geometry."""
    a = np.asarray(geometries, dtype=object)
    reasons = np.full(len(a), "invalid", dtype=object)
    valid = sh.is_valid(a) & ~sh.is_empty(a) & np.isin(sh.get_type_id(a), [3, 6])
    reasons[valid] = "small"
    keep = np.flatnonzero(valid & (sh.area(a) >= 1))
    reasons[keep] = "edge"
    ext = sh.bounds(a[keep])
    grid = np.floor(ext[:, :2] / [400, 300]).astype(int)
    offset = ext - (grid * [400, 300])[:, [0, 1, 0, 1]]
    interior = (
        (offset[:, :2] >= MARGIN) & (offset[:, 2:] <= np.array([400, 300]) - MARGIN)
    ).all(axis=1)
    cells, indices = np.unique(grid[interior], axis=0, return_inverse=True)
    tags = np.array([sheet(x, y) for x, y in cells], dtype=object)
    reasons[keep[interior]] = tags[indices]
    return reasons


def summarize(counts, sizes):
    bad, small, edge = (counts[k] for k in ("invalid", "small", "edge"))
    total = sum(counts.values())
    paired = {t: n for t, n in counts.items() if t in sizes}
    matched = sum(paired.values())
    outside = total - bad - small - edge - matched
    options = [t for t in paired if sizes[t] <= SHEET_BUDGET]
    best = min(options, key=lambda t: (-paired[t], t), default="")
    return (
        total,
        bad,
        small,
        edge,
        outside,
        matched,
        len(paired),
        best,
        paired.get(best, 0),
        sizes.get(best, 0),
    )


def scan(db, files, sizes, code, city, link):
    total = metadata(files, code, city, link)
    path = files[code + "-lod0.parquet"][0]
    validate_data(db, path, code, total)
    quality = ("", "", "")
    if code in CHECK_QUALITY:
        quality = quality_summary(db, path, files[code + "-quality.parquet"][0], total)
    cur = db.execute("SELECT ST_AsWKB(GEOM) FROM read_parquet(?)", [str(path)])
    counts = Counter()
    while rows := cur.fetchmany(BATCH):
        counts.update(classify(project(r[0] for r in rows)))
        sleep(0.015)
    info = summarize(counts, sizes)
    if info[0] != total or (code in PILOTS and info[7] != PILOTS[code]):
        raise ValueError(f"Unexpected coverage or pilot sheet: {code}")
    return (code, city, 2023, *info, *quality, PILOTS.get(code, ""))


def generate(cache, out, fetch=False):
    sizes, stats = inventories(cache, fetch)
    files = sources(cache, {"shizuoka", "quality"}, fetch)
    rows = []
    with connect() as db:
        for code, (city, link) in sorted(municipalities().items()):
            row = scan(db, files, sizes, code, city, link)
            print(code, row[3], row[8], row[10], flush=True)
            rows.append(row)
    write_csv(out / "virtual-layers.csv", LAYERS_HEADER, stats)
    write_csv(out / "virtual-mesh.csv", HEADER, rows)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=Path("work/sources/paired"))
    p.add_argument("--out", type=Path, default=Path("work/check"))
    p.add_argument(
        "--fetch", action="store_true", help="Download missing files, one at a time"
    )
    args = p.parse_args()
    generate(args.cache, args.out, args.fetch)
