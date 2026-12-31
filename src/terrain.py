"""Compute a ground elevation from the independent terrain layer in the PLATEAU archive.
No building elevations enter the estimator. Interpolate the TIN at footprint edges sampled <=1 m apart.
"""

import argparse
import re
from pathlib import Path
from time import perf_counter
from zipfile import ZipFile

import geopandas as gpd
import numpy as np
import shapely as sh
from numba import njit
from pyproj import Transformer

CELL = 0.00007


@njit(cache=True)
def grid(x, y, ox, oy, nx, ny):
    head = np.full(nx * ny, -1, np.int32)
    prev = np.empty(len(x), np.int32)
    for i in range(len(x)):
        j = int((x[i] - ox) / CELL) + int((y[i] - oy) / CELL) * nx
        prev[i] = head[j]
        head[j] = i
    return head, prev


@njit(cache=True)
def fill_terrain(x, y, ox, oy, nx, ny, head, prev, triangle, h):
    for t in triangle:
        ay, ax, az, by, bx, bz, cy, cx, cz = t[:9]
        if min(az, bz, cz) < -100 or max(az, bz, cz) > 5000:
            continue
        x1 = max(0, int((min(ax, bx, cx) - ox) / CELL))
        x2 = min(nx - 1, int((max(ax, bx, cx) - ox) / CELL))
        y1 = max(0, int((min(ay, by, cy) - oy) / CELL))
        y2 = min(ny - 1, int((max(ay, by, cy) - oy) / CELL))
        det = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        if abs(det) < 1e-20:
            continue
        for row in range(y1, y2 + 1):
            for col in range(x1, x2 + 1):
                i = head[row * nx + col]
                while i != -1:
                    if np.isnan(h[i]):
                        u = ((by - cy) * (x[i] - cx) + (cx - bx) * (y[i] - cy)) / det
                        v = ((cy - ay) * (x[i] - cx) + (ax - cx) * (y[i] - cy)) / det
                        if u >= -1e-8 and v >= -1e-8 and u + v <= 1 + 1e-8:
                            h[i] = az * u + bz * v + cz * (1 - u - v)
                    i = prev[i]


def triangles(stream):
    tail = b""
    while chunk := stream.read(4 * 1024 * 1024):
        data = tail + chunk
        end = data.rfind(b"</gml:posList>")
        if end < 0:
            tail = data
            if len(tail) > 8000000:
                raise ValueError("unexpected TIN layout")
            continue
        data, tail = data[: end + 14], data[end + 14 :]
        coords = re.findall(rb"<gml:posList[^>]*>([^<]+)</gml:posList>", data)
        arr = np.fromstring(b" ".join(coords), sep=" ")
        if len(arr) != 12 * len(coords):
            raise ValueError("unexpected TIN encoding")
        yield arr.reshape(-1, 12)
    if b"<gml:posList" in tail:
        raise ValueError("unexpected partial TIN")


def estimate(geometry, source):
    start = perf_counter()
    xy, ids = sh.get_coordinates(
        sh.segmentize(sh.boundary(geometry), max_segment_length=1.0), return_index=True
    )
    tr = Transformer.from_crs(geometry.crs, 6668, always_xy=True)
    x, y = tr.transform(xy[:, 0], xy[:, 1])
    if not (120 < x.min() and x.max() < 155 and 20 < y.min() and y.max() < 46):
        raise ValueError("unexpected coordinates")
    ox, oy = x.min() - CELL, y.min() - CELL
    nx, ny = int((x.max() - ox) / CELL) + 2, int((y.max() - oy) / CELL) + 2
    head, prev = grid(x, y, ox, oy, nx, ny)
    h = np.full(len(x), np.nan)
    print("samples", len(x), "cells", nx, ny, flush=True)
    n = 0
    with ZipFile(source) as f:
        names = sorted(
            [k for k in f.namelist() if "udx/dem/" in k and k.endswith(".gml")]
        )
        for i, k in enumerate(names):
            with f.open(k) as stream:
                for tri in triangles(stream):
                    if len(tri):
                        fill_terrain(x, y, ox, oy, nx, ny, head, prev, tri, h)
                        n += len(tri)
            print(
                i + 1,
                "/",
                len(names),
                k,
                n,
                round(perf_counter() - start, 2),
                flush=True,
            )
    low = np.full(len(geometry), np.inf)
    high = np.full(len(geometry), -np.inf)
    use = np.isfinite(h)
    np.minimum.at(low, ids[use], h[use])
    np.maximum.at(high, ids[use], h[use])
    ratio = np.bincount(ids[use], minlength=len(low)) / np.maximum(
        np.bincount(ids, minlength=len(low)), 1
    )
    low[ratio < 1] = np.nan
    high[ratio < 1] = np.nan
    return low, high - low, ratio


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("src", type=Path)
    p.add_argument("archive", type=Path)
    p.add_argument("out", type=Path)
    a = p.parse_args()
    g = gpd.read_parquet(a.src)
    g["base_m"], g["ground_range_m"], g["ground_coverage"] = estimate(
        g.geometry, a.archive
    )
    g["roof_m"] = g.base_m + g.est_h_m
    g["base_err_m"] = (g.base_m - g.ref_floor_m).where(g.use_main)
    g["roof_err_m"] = (g.roof_m - g.ref_roof_m).where(g.use_main)
    g.to_parquet(a.out, index=False, compression="zstd", schema_version="1.0.0")
    print(
        "ground available",
        g.base_m.notna().sum(),
        "extrudable",
        g.roof_m.notna().sum(),
        "base MAE",
        g.base_err_m.abs().mean(),
    )
