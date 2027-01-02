"""Screen nationwide 1 km mesh centres against GSI overview layers."""

import argparse
import csv
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd
import shapely as sh

from source_index import LAYERS, ROOT, inputs, polygons, save

CODE = "市区町村コード"


def municipal_index():
    with (ROOT / "docs/municipalities.csv").open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    index = {r[CODE]: r for r in rows}
    if len(rows) != len(index):
        raise ValueError("Duplicate municipal codes")
    return index


def consolidate(code, name, index):
    """Keep special wards separate. Roll up designated-city wards within prefecture."""
    if code in index:
        if name != index[code]["市区町村"]:
            raise ValueError(f"Unexpected city name for {code}")
        return code
    matches = [
        c
        for c, row in index.items()
        if code[:2] == c[:2]
        and name.endswith("区")
        and row["市区町村"].endswith("市")
        and name.startswith(row["市区町村"])
    ]
    if len(matches) > 1:
        raise ValueError(f"Ambiguous ward: {code}")
    return matches[0] if matches else code


def records(path, index):
    """Unique municipality–mesh pairs, including neighbours outside the project."""
    codes = {}
    groups = defaultdict(set)
    with path.open(encoding="cp932", newline="") as f:
        rows = csv.reader(f)
        header = next(rows)
        if header[:3] != [
            "都道府県市区町村コード",
            "市区町村名",
            "基準メッシュ・コード",
        ]:
            raise ValueError(f"Unexpected mesh header: {path}")
        for row in rows:
            if not row:
                continue
            code, name, cell = row[:3]
            if (
                len(code) != 5
                or not code.isdecimal()
                or code[:2] != path.stem[-2:]
                or len(cell) != 8
                or not cell.isdecimal()
            ):
                raise ValueError(f"Invalid mesh row: {row}")
            if (code, name) not in codes:
                codes[code, name] = consolidate(code, name, index)
            groups[codes[code, name]].add(int(cell))
    return {
        code: np.array(sorted(cells), dtype=np.int32) for code, cells in groups.items()
    }


def centers(ids):
    row = ids // 1000000 * 80 + ids // 1000 % 10 * 10 + ids // 10 % 10
    col = ids // 10000 % 100 * 80 + ids // 100 % 10 * 10 + ids % 10
    if np.any((ids // 1000 % 10 > 7) | (ids // 100 % 10 > 7)):
        raise ValueError("Invalid second mesh")
    return sh.points(100 + (col + 0.5) / 80, (row + 0.5) / 120)


def layer_parts(paths):
    """Fix self-touching rings, ignoring any collapsed parts without area."""
    parts = []
    for shape, _ in polygons(paths):
        if not shape.is_valid:
            shape = sh.make_valid(shape)
        for part in sh.get_parts(shape):
            if part.geom_type in ("Polygon", "MultiPolygon") and part.area > 0:
                parts.append(part)
    if not parts:
        raise ValueError("No coverage polygons")
    return parts


def screen(ids, layers):
    index = sh.STRtree(centers(ids))
    hits = {}
    for layer, areas in layers.items():
        mask = np.zeros(len(ids), dtype=bool)
        _, matches = index.query(areas, predicate="intersects")
        mask[matches] = True
        hits[layer] = mask
    return hits


def aggregate(memberships, index, layers):
    ids, counts = np.unique(
        np.concatenate(list(memberships.values())), return_counts=True
    )
    single = counts == 1
    matches = screen(ids, layers)
    rows = []
    for code, entry in index.items():
        if code not in memberships:
            raise ValueError(f"Missing statistical mesh list: {code}")
        ix = np.searchsorted(ids, memberships[code])
        output = {k: entry[k] for k in (CODE, "都道府県", "市区町村")}
        output.update({"対象メッシュ": len(ix), "単独メッシュ": int(single[ix].sum())})
        for name, mask in matches.items():
            output[name + "該当"] = int(mask[ix].sum())
            output[name + "単独該当"] = int((mask[ix] & single[ix]).sum())
        rows.append(output)
    return pd.DataFrame(rows).sort_values(CODE)


def build(paths):
    index = municipal_index()
    areas = {}
    for prefecture in range(1, 48):
        groups = records(paths[f"stat-{prefecture:02d}.csv"], index)
        if set(areas) & set(groups):
            raise ValueError("Duplicate municipal records across prefectures")
        areas.update(groups)
    layers = {
        label: layer_parts(p for n, p in paths.items() if n.startswith(layer + "-5-"))
        for layer, label in zip(LAYERS, ("DEM1A", "DEM5A", "地理院点群"), strict=True)
    }
    return aggregate(areas, index, layers)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=Path("work/sources"))
    p.add_argument(
        "--fetch", action="store_true", help="Fetch missing public index files only"
    )
    p.add_argument("--out", type=Path, default=Path("work/check"))
    args = p.parse_args()
    df = build(inputs(args.cache, {"national"}, args.fetch))
    save(df, args.out / "municipal-mesh.csv")
    print("Municipalities with at least one centre:")
    print(df.iloc[:, 3:].gt(0).sum().to_string())
