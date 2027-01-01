"""Shimada small-building check on three new sheets, isolated from the pilot."""

import argparse
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import shapely as sh

from fetch_shimada_lidar import EXTRA, FOLDER, TILES
from shimada_lidar import compare, estimate, read_footprints, read_tile, tile_bounds
from shimada_report import save


def rank_sheets(g):
    """Choose complete footprints by size and reference availability, never error."""
    left, bottom, right, top = g.bounds.to_numpy().T
    col = np.floor((left + 40000) / 400).astype(int)
    row = np.floor((-120000 - top) / 300).astype(int)
    inside = (
        g.geom_ok
        & (col >= 0)
        & (col < 100)
        & (row >= 0)
        & (row < 100)
        & (right <= -40000 + 400 * (col + 1))
        & (bottom >= -120000 - 300 * (row + 1))
    )
    tile = [f"08OD{y // 10}{x // 10}{y % 10}{x % 10}" for x, y in zip(col, row)]
    small = g.storeys.isna() & (g.area < 30)
    paired = g.pair_ok & g.ref_valid & g.height_type.eq("2") & np.isfinite(g.ref_h_m)
    info = pd.DataFrame({"tile": tile, "small": small, "matched": small & paired})
    counts = info[inside & ~info.tile.isin(TILES)].groupby("tile").sum()
    return counts.sort_values(
        ["matched", "small", "tile"], ascending=[False, False, True]
    )


def sample_sheet(grid, tile, original):
    target = grid[
        grid.geom_ok & sh.covered_by(grid.geometry.array, sh.box(*tile_bounds(tile)))
    ]
    target = target.reset_index(drop=True).copy()
    if target.empty:
        raise ValueError(f"Missing buildings in {tile}")
    target["tile"] = tile
    outer = target.geometry.to_numpy()
    inner = sh.buffer(outer, -0.5, join_style="mitre")
    # One pass over the LAS; empty inner polygons are retained with zero samples.
    both = np.concatenate([outer, inner])
    samples, meta = read_tile(original / (tile + ".zip"), tile, both)
    full = samples.iloc[: len(target)]
    core = samples.iloc[len(target) :].reset_index(drop=True)
    out = target.join(
        estimate(
            full,
            target.area,
            target.base_m,
            target.ground_coverage,
            target.ground_range_m,
        )
    )
    out["inner_points"] = core.point_count
    out["inner_median_m"] = core.lp_roof_m.where(core.point_count >= 10)
    # This is a roof sensitivity test, without re-estimating the ground.
    out["change_m"] = (out.inner_median_m - out.lp_roof_m).where(out.lp_h_m.notna())
    return out, meta


def run(grid_path, original, work):
    pa.set_cpu_count(1)
    pa.set_io_thread_count(1)
    grid = read_footprints(grid_path)
    ranking = rank_sheets(grid)
    if tuple(ranking.head(len(EXTRA)).index) != EXTRA:
        raise ValueError(
            "The grid no longer yields the study sheets. Check the data edition."
        )
    print(ranking.head(5).to_string(), flush=True)
    work.mkdir(exist_ok=True, parents=True)
    frames, records = [], []
    for tile in EXTRA:
        part, record = sample_sheet(grid, tile, original)
        frames.append(part)
        records.append(record)
        print(tile, record["points"], len(part), flush=True)
        time.sleep(0.5)
    g = compare(pd.concat(frames, ignore_index=True))
    if not g.source_id.is_unique:
        raise ValueError("Duplicate footprint across sheets")
    g.to_parquet(
        work / "extra.parquet", index=False, compression="zstd", schema_version="1.0.0"
    )
    save(pd.DataFrame(records), work / "shimada_extra_tiles.csv")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("grid", type=Path)
    parser.add_argument("--original", type=Path, default=FOLDER)
    parser.add_argument("--work", type=Path, default=Path("work/shimada_extra"))
    args = parser.parse_args()
    run(args.grid, args.original, args.work)
