"""Height estimation on an existing footprint, with no access to reference elevations."""

import argparse
import json
from collections import defaultdict
from pathlib import Path
from time import perf_counter

import geopandas as gpd
import laspy
import numpy as np
import pandas as pd
import shapely as sh
from numba import njit
from scipy.spatial import cKDTree

from survey import repair


@njit(cache=True)
def index_points(x, y, z, cls, withheld, x0, y0, nx, ny):
    """Regular index for exact point-in-polygon queries; 1 m ground cells for interpolation."""
    dx = 5
    nc = (nx + dx - 1) // dx
    nr = (ny + dx - 1) // dx
    head = np.full(nc * nr, -1, np.int32)
    following = np.full(len(x), -1, np.int32)
    grid = np.zeros((nx * ny, 4), np.float64)
    invalid = 0
    for i in range(len(x)):
        if withheld[i] or cls[i] == 7 or cls[i] == 18 or not np.isfinite(z[i]):
            invalid += 1
            continue
        col = int(x[i] - x0)
        row = int(y[i] - y0)
        if row < 0 or row >= ny or col < 0 or col >= nx:
            invalid += 1
            continue
        k = (row // dx) * nc + col // dx
        following[i] = head[k]
        head[k] = i
        if cls[i] == 2:
            j = row * nx + col
            grid[j, 0] += x[i]
            grid[j, 1] += y[i]
            grid[j, 2] += z[i]
            grid[j, 3] += 1
    return head, following, grid, invalid


@njit(cache=True)
def in_ring_system(x, y, edges):
    """Odd/even rule covers interior rings and disjoint parts of a validated MultiPolygon."""
    inside = False
    for a, b, c, d in edges:
        if (b > y) != (d > y) and x < (c - a) * (y - b) / (d - b) + a:
            inside = not inside
    return inside


@njit(cache=True)
def collect_edges(x, y, z, head, following, x0, y0, nx, ny, bounds, edges):
    left, bottom, right, top = bounds
    nc = (nx + 4) // 5
    nr = (ny + 4) // 5
    lo = max(0, int((left - x0) // 5))
    hi = min(nc - 1, int((right - x0) // 5))
    bot = max(0, int((bottom - y0) // 5))
    last = min(nr - 1, int((top - y0) // 5))
    found = []
    for row in range(bot, last + 1):
        for col in range(lo, hi + 1):
            i = head[row * nc + col]
            while i >= 0:
                if (
                    left <= x[i] <= right
                    and bottom <= y[i] <= top
                    and in_ring_system(x[i], y[i], edges)
                ):
                    found.append(z[i])
                i = following[i]
    return np.array(found, dtype=np.float64)


def edges_for(g):
    coords, idx = sh.get_coordinates(sh.get_rings(sh.get_parts(g)), return_index=True)
    return np.column_stack([coords[:-1], coords[1:]])[idx[1:] == idx[:-1]]


def sample_ground(geoms, ground, k=4, step=1.0, radius=20.0):
    """Approximate bottom from the lowest 1 m contour sample. Do not fill long gaps."""
    points, ids = sh.get_coordinates(
        sh.segmentize(sh.boundary(geoms), max_segment_length=step), return_index=True
    )
    tree = cKDTree(ground[:, :2])
    n = len(geoms)
    base = np.full(n, np.inf)
    worst = np.zeros(n)
    top = np.full(n, -np.inf)
    covered = np.zeros(n, dtype=np.int64)
    npts = np.bincount(ids, minlength=n)
    for i in range(0, len(points), 200000):
        part = points[i : i + 200000]
        which = ids[i : i + 200000]
        dist, rx = tree.query(part, k=k, workers=2)
        ok = dist[:, -1] <= radius
        val = ground[rx, 2]
        weights = 1.0 / np.maximum(dist, 1e-4) ** 2
        z = (val * weights).sum(axis=1) / weights.sum(axis=1)
        np.minimum.at(base, which[ok], z[ok])
        np.maximum.at(top, which[ok], z[ok])
        np.maximum.at(worst, which, dist[:, -1])
        covered += np.bincount(which[ok], minlength=n)
    fraction = covered / np.maximum(npts, 1)
    base[covered != npts] = np.nan
    base[~np.isfinite(base)] = np.nan
    return base, top - base, worst, fraction


def las_header(path):
    with laspy.open(path) as f:
        h = f.header
        crs = h.parse_crs()
        epsg = crs.to_epsg() if crs is not None else None
        if (crs is not None and epsg != 6677) or not path.name.upper().startswith(
            "09LD"
        ):
            raise ValueError(f"Check LAS CRS for {path.name}: {epsg}")
        if np.any((h.maxs - h.mins)[:2] > [400.01, 300.01]):
            raise ValueError(f"Expected 400 by 300 m Tokyo mesh: {path.name}")
        return {
            "tile": path.stem,
            "count": h.point_count,
            "created": str(h.creation_date),
            "file_epsg": epsg,
            "xmin": float(h.mins[0]),
            "ymin": float(h.mins[1]),
            "xmax": float(h.maxs[0]),
            "ymax": float(h.maxs[1]),
        }


def estimate(g, paths, cache_folder=None):
    # No reference heights, usage, floors or source quality codes reach the estimator.
    if g.crs.to_epsg() != 6677:
        raise ValueError("Expected Japan Plane Rectangular CS IX")
    if not len(paths):
        raise ValueError("No LAS files found")
    tiles = pd.DataFrame([las_header(p) for p in paths])
    rect = sh.box(
        tiles.xmin.to_numpy() - 0.002,
        tiles.ymin.to_numpy() - 0.002,
        tiles.xmax.to_numpy() + 0.002,
        tiles.ymax.to_numpy() + 0.002,
    )
    mask = sh.union_all(rect)
    inside = sh.covered_by(g.array, mask)
    intersects = sh.intersects(g.array, mask)
    selected = np.flatnonzero(inside)
    print(
        "input",
        len(g),
        "in tiles",
        int(inside.sum()),
        "cross edge",
        int((intersects & ~inside).sum()),
        "points",
        int(tiles["count"].sum()),
        flush=True,
    )
    if not len(selected):
        raise ValueError("No footprint fully covered by LAS")
    polys = g.array.take(selected)
    tree = sh.STRtree(polys)
    b = sh.bounds(polys)
    elevation = defaultdict(list)
    used_tiles = defaultdict(list)
    cells = []
    t0 = perf_counter()
    if cache_folder:
        cache_folder.mkdir(parents=True, exist_ok=True)
    for n, (p, bounds, row) in enumerate(zip(paths, rect, tiles.itertuples())):
        targets = tree.query(bounds, predicate="intersects")
        # Tile caches only hold extracted z values and non-empty ground cells.
        cache = cache_folder / (p.stem + ".npz") if cache_folder else None
        if cache and cache.exists():
            with np.load(cache) as data:
                if not np.array_equal(data["ix"], targets):
                    raise ValueError("Stale tile cache. Use a fresh work directory.")
                ground = data["ground"]
                point_sets = (
                    np.split(data["samples"], data["ends"][:-1]) if len(targets) else []
                )
                invalid = int(data["invalid"])
        else:
            las = laspy.read(p)
            x = np.asarray(las.x)
            y = np.asarray(las.y)
            z = np.asarray(las.z)
            cls = np.asarray(las.classification)
            withheld = np.asarray(las.withheld)
            x0, y0 = np.floor([row.xmin, row.ymin])
            nx, ny = int(row.xmax - x0) + 1, int(row.ymax - y0) + 1
            head, next_id, grid, invalid = index_points(
                x, y, z, cls, withheld, x0, y0, nx, ny
            )
            grid = grid[grid[:, 3] > 0]
            ground = grid[:, :3] / grid[:, 3:4]
            point_sets = [
                collect_edges(
                    x, y, z, head, next_id, x0, y0, nx, ny, b[k], edges_for(polys[k])
                )
                for k in targets
            ]
            if cache:
                np.savez(
                    cache,
                    ix=targets,
                    ground=ground,
                    invalid=invalid,
                    ends=np.cumsum(list(map(len, point_sets))),
                    samples=np.concatenate(point_sets)
                    if point_sets
                    else np.array([], dtype=float),
                )
            del las, x, y, z, cls, withheld, head, next_id, grid
        tiles.loc[n, "ground_1m_cells"] = len(ground)
        tiles.loc[n, "dropped_points"] = invalid
        tiles.loc[n, "n_footprints"] = len(targets)
        cells.append(ground)
        for k, values in zip(targets, point_sets):
            used_tiles[k].append(p.stem)
            if len(values):
                elevation[k].append(values)
        if n % 8 == 0 or n == len(paths) - 1:
            print(
                f"{n + 1}/{len(paths)} {p.stem} buildings={len(targets)} ground_cells={len(ground)} elapsed={perf_counter() - t0:.1f}s",
                flush=True,
            )
    out = pd.DataFrame(index=selected)
    out["las_tiles"] = ["|".join(sorted(used_tiles[k])) for k in range(len(selected))]
    counts = np.zeros(len(out), dtype="int64")
    q = np.full((len(out), 3), np.nan)
    for k, vals in elevation.items():
        vals = np.concatenate(vals)
        counts[k] = len(vals)
        q[k] = np.quantile(vals, [0.25, 0.50, 0.75])
    out["point_count"] = counts
    out["area_m2"] = sh.area(polys)
    out["point_density"] = counts / out.area_m2
    out["z_iqr_m"] = q[:, 2] - q[:, 0]
    out["roof_m"] = q[:, 1]
    (
        out["base_m"],
        out["ground_range_m"],
        out["ground_radius_m"],
        out["ground_coverage"],
    ) = sample_ground(polys, np.concatenate(cells))
    raw = out.roof_m - out.base_m
    out["status"] = np.select(
        [out.point_count < 10, out.ground_coverage < 1, raw.isna(), raw <= 0],
        ["too_few_points", "ground_incomplete", "no_estimate", "nonpositive_height"],
        "estimated",
    )
    out["est_h_m"] = raw.where(out.status == "estimated")
    # Screening uses estimator inputs only, never reference errors.
    out["review_flag"] = (
        (out.z_iqr_m > 5)
        | (out.ground_radius_m > 10)
        | (out.point_density < 2)
        | (out.ground_range_m > 5)
    )
    return out, tiles, int((intersects & ~inside).sum())


def calculate(ref, paths, code, out, cache_folder=None):
    ref = repair(ref.to_crs(6677).reset_index(drop=True))
    subset = ref.loc[ref.geom_ok].reset_index(drop=True)
    predictions, tiles, edge_count = estimate(subset.geometry, paths, cache_folder)
    result = subset.loc[predictions.index].join(predictions)
    result["use_main"] = (
        result.est_h_m.notna() & result.ref_valid & result.height_type.eq("2")
    )
    result["err_m"] = (result.est_h_m - result.ref_h_m).where(result.use_main)
    result["roof_err_m"] = (result.roof_m - result.ref_roof_m).where(result.use_main)
    result["base_err_m"] = (result.base_m - result.ref_floor_m).where(result.use_main)
    result["method"] = "las_median_ground_idw"
    result.to_parquet(out, index=False, schema_version="1.0.0", compression="zstd")
    tiles.to_csv(out.with_suffix(".csv"), index=False, encoding="utf-8-sig")
    out.with_suffix(".json").write_text(
        json.dumps(
            {
                "code": code,
                "total": len(ref),
                "invalid": int((~ref.geom_ok).sum()),
                "edge_excluded": edge_count,
                "in_footprint": len(result),
                "coverage": int(result.est_h_m.notna().sum()),
                "main": int(result.use_main.sum()),
                "points": int(tiles["count"].sum()),
                "tiles": len(tiles),
            },
            indent=2,
        ),
        encoding="utf8",
    )
    print(
        "status",
        result.status.value_counts().to_dict(),
        "main",
        result.use_main.sum(),
        "MAE",
        result.err_m.abs().mean(),
        "MdAE",
        result.err_m.abs().median(),
        "P90",
        result.err_m.abs().quantile(0.9),
        flush=True,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("ref", type=Path)
    p.add_argument("las_folder", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("code")
    p.add_argument("--cache", type=Path, default=None)
    a = p.parse_args()
    a.out.parent.mkdir(exist_ok=True, parents=True)
    paths = sorted(a.las_folder.glob("09LD*.las"))
    if len({p.stem.lower() for p in paths}) != len(paths):
        raise ValueError("Duplicate tiles")
    calculate(gpd.read_parquet(a.ref), paths, a.code, a.out, a.cache)
