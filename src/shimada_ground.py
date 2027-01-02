"""Independent ground surface for Shimada. Source: VIRTUAL SHIZUOKA, LP 0.5 m grid."""

import argparse
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import geopandas as gpd
import numpy as np
import pandas as pd
import pyarrow.csv as pac
import shapely as sh
from scipy.ndimage import map_coordinates


def tag(xleft, ytop):
    """JGD2011 plane VIII; works only for this study zone (08OD)."""
    x, y = round((xleft + 40000) / 400), round((-ytop - 120000) / 300)
    if not (0 <= x < 100 and 0 <= y < 100):
        raise ValueError("This loader is for the 08OD area only")
    return f"08od{y // 10}{x // 10}{y % 10}{x % 10}"


def read_tile(file, xleft, ytop, *, expected_tile=None):
    with ZipFile(file) as z:
        members = [n for n in z.namelist() if n.lower().endswith(".txt")]
        if expected_tile and (
            len(members) != 1 or Path(members[0]).stem.upper() != expected_tile
        ):
            raise ValueError(f"Unexpected grid member in {file}")
        payload = z.read(members[0])
    t = pac.read_csv(
        BytesIO(payload),
        read_options=pac.ReadOptions(
            column_names=["seq", "x", "y", "z", "flag"],
            block_size=1 << 20,
            use_threads=False,
        ),
        convert_options=pac.ConvertOptions(
            column_types={
                "x": "float64",
                "y": "float64",
                "z": "float64",
                "flag": "int32",
            }
        ),
    )
    x = t["x"].to_numpy()
    y = t["y"].to_numpy()
    col = np.rint((x - xleft) * 2 - 0.5).astype(int)
    row = np.rint((ytop - y) * 2 - 0.5).astype(int)
    if ((row < 0) | (row >= 600) | (col < 0) | (col >= 800)).any():
        raise ValueError(file.name)
    if expected_tile and (
        len(row) != 600 * 800
        or not np.all(np.bincount(row * 800 + col, minlength=480000) == 1)
        or not np.allclose(x, xleft + 0.25 + col / 2, atol=1e-5, rtol=0)
        or not np.allclose(y, ytop - 0.25 - row / 2, atol=1e-5, rtol=0)
    ):
        raise ValueError(f"Expected a complete 0.5 m grid for {expected_tile}")
    h = t["z"].to_numpy()
    ok = (t["flag"].to_numpy() != -9999) & (h > -100) & (h < 4000)
    arr = np.full((600, 800), np.nan)
    arr[row[ok], col[ok]] = h[ok]
    return arr


def estimate(geo, folder):
    if geo.crs.to_epsg() != 6676:
        raise ValueError("Expected EPSG:6676")
    points, index = sh.get_coordinates(
        sh.segmentize(sh.boundary(geo), max_segment_length=1.0), return_index=True
    )
    gx = np.floor(points[:, 0] / 400).astype(int)
    gy = np.floor(points[:, 1] / 300).astype(int)
    key = gx * 10000 + gy
    order = np.argsort(key)
    _vals, first, cnt = np.unique(key[order], return_index=True, return_counts=True)
    z = np.full(len(points), np.nan)
    records = []
    for l, (j, n) in enumerate(zip(first, cnt), 1):
        idx = order[j : j + n]
        col = gx[idx[0]] * 400
        top = gy[idx[0]] * 300 + 300
        name = tag(col, top)
        file = folder / (name + ".zip")
        if file.exists():
            grid = read_tile(file, col, top)
            xx = (points[idx, 0] - col) * 2 - 0.5
            yy = (top - points[idx, 1]) * 2 - 0.5
            # At the outermost half cell use nearest edge, with no extrapolation into nodata.
            z[idx] = map_coordinates(grid, [yy, xx], order=1, mode="nearest")
        records.append(
            {
                "tile": name,
                "present": file.exists(),
                "samples": n,
                "supported": np.isfinite(z[idx]).sum(),
            }
        )
        if l % 40 == 0 or l == len(first):
            print(l, "/", len(first), name, flush=True)
    return (*ground_range(z, index, len(geo)), pd.DataFrame(records))


def ground_range(z, index, size):
    """Leave the base undefined if any point along the boundary lacks support."""
    good = np.isfinite(z)
    low = np.full(size, np.inf)
    high = np.full(size, -np.inf)
    np.minimum.at(low, index[good], z[good])
    np.maximum.at(high, index[good], z[good])
    coverage = np.bincount(index[good], minlength=size) / np.maximum(
        np.bincount(index, minlength=size), 1
    )
    low[coverage < 1] = np.nan
    high[coverage < 1] = np.nan
    return low, high - low, coverage


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("survey", type=Path)
    p.add_argument("grid_dir", type=Path)
    p.add_argument("output", type=Path)
    a = p.parse_args()
    g = gpd.read_parquet(a.survey)
    g["base_m"], g["ground_range_m"], g["ground_coverage"], stats = estimate(
        g.geometry, a.grid_dir
    )
    g["roof_m"] = g.base_m + g.est_h_m
    g["base_err_m"] = (g.base_m - g.ref_floor_m).where(g.use_main)
    g["roof_err_m"] = (g.roof_m - g.ref_roof_m).where(g.use_main)
    g.to_parquet(a.output, index=False, compression="zstd", schema_version="1.0.0")
    stats.to_csv(a.output.with_suffix(".csv"), index=False)
    print(
        "base available",
        g.base_m.notna().sum(),
        "extrudable",
        g.roof_m.notna().sum(),
        "ground MAE",
        g.base_err_m.abs().mean(),
    )
