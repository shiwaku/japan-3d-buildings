"""Optional check of the generated HTML against the original LAS and ground grids."""

import argparse
import json
import re
import sys
from itertools import pairwise
from pathlib import Path

import numpy as np
import shapely as sh
from check_shimada_sample import direct

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from shimada_ground import read_tile
from shimada_report import path_data
from virtual_heights import footprints, inputs
from virtual_index import bounds
from virtual_mesh import PILOTS, connect


def sample_rows(rows):
    compared = [r for r in rows if r["delta_m"] is not None]
    picks = [
        max(compared, key=lambda r: abs(r["delta_m"])),
        min(compared, key=lambda r: abs(r["delta_m"])),
        min(rows, key=lambda r: r["area"]),
        max(rows, key=lambda r: r["area"]),
    ]
    for group in (
        [r for r in rows if "untested" in r["flags"]],
        [r for r in rows if "boundary" in r["flags"]],
        [r for r in rows if r["lp_h_m"] is None],
        [
            r
            for r in rows
            if r["kind"] == "0" and not r["flags"] and r["lp_h_m"] is not None
        ],
    ):
        picks.extend(group[:1])
    return {r["path"]: r for r in picks}


def base(poly, grid, left, top):
    """Manually interpolate the four neighbouring cells at each boundary sample."""
    values = []
    for ring in sh.get_rings(sh.get_parts(poly)):
        coords = sh.get_coordinates(ring)
        for start, end in pairwise(coords):
            n = int(np.ceil(np.linalg.norm(end - start)))
            for x, y in np.linspace(start, end, n, endpoint=False):
                u, v = (x - left) * 2 - 0.5, (top - y) * 2 - 0.5
                i, j = int(u), int(v)
                dx, dy = u - i, v - j
                value = (1 - dy) * (
                    (1 - dx) * grid[j, i] + dx * grid[j, i + 1]
                ) + dy * ((1 - dx) * grid[j + 1, i] + dx * grid[j + 1, i + 1])
                values.append(value)
    return np.min(values)


def check(cache, path):
    files = inputs(cache, False)
    content = path.read_text(encoding="utf-8")
    payload = re.search(
        r'<script id="observations" type="application/json">(.+?)</script>', content
    )
    pages = json.loads(payload.group(1))
    assert pages.keys() == PILOTS.keys()
    count = 0
    with connect() as db:
        for code, tile in PILOTS.items():
            outer, model = footprints(
                db,
                files[code + "-lod0.parquet"][0],
                files[code + "-quality.parquet"][0],
                tile,
            )
            x, _, _, y = bounds(tile)
            shapes = {path_data(g, x, y): (g, i) for i, g in enumerate(outer)}
            rows = pages[code]["rows"]
            assert len(rows) == len(outer) == len(shapes)
            assert set(shapes) == {r["path"] for r in rows}
            for r in rows:
                record = model.iloc[shapes[r["path"]][1]]
                assert record.kind == r["kind"]
                if record.kind == "2":
                    assert abs(record.reference_m - r["reference_m"]) < 1e-5
                else:
                    assert r["reference_m"] is None and r["delta_m"] is None
            picks = sample_rows(rows)
            polygons = {(p, False): shapes[p][0] for p in picks}
            for p in picks:
                core = sh.buffer(shapes[p][0], -0.5, join_style="mitre")
                if not core.is_empty:
                    polygons[p, True] = core
            z = direct(files[tile + "-Original.zip"][0], polygons)
            grid = read_tile(files[tile + "-Grid.zip"][0], x, y, expected_tile=tile)
            for p, r in picks.items():
                points = z[p, False]
                assert len(points) == r["point_count"]
                median = np.median(points)
                bottom = base(shapes[p][0], grid, x, y)
                assert abs(median - r["lp_roof_m"]) < 1e-5
                assert abs(bottom - r["base_m"]) < 1e-5
                if r["lp_h_m"] is not None:
                    assert abs(median - bottom - r["lp_h_m"]) < 1e-5
                else:
                    assert len(points) < 10 or median <= bottom
                inner = z.get((p, True), [])
                if len(inner) >= 10 and r["lp_h_m"] is not None:
                    assert abs(np.median(inner) - median - r["shift_m"]) < 1e-5
                else:
                    assert r["shift_m"] is None
            count += len(picks)
            print(tile, len(rows), "matched", len(picks), "direct", flush=True)
    print("Direct checks", count)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=Path("work/sources/paired"))
    p.add_argument("--map", type=Path, default=Path("work/virtual-shizuoka.html"))
    args = p.parse_args()
    check(args.cache, args.map)
