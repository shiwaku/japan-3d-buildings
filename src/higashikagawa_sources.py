"""Identify source surveys for pending roofs, without inferring any height."""

import argparse
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pyarrow as pa
import shapely as sh

from higashikagawa_review import partition
from source_index import DEM1, DEM5, POINTS, ROOT, inputs, mesh3, polygons, save

SOURCES = ("R01H0059", "R02H0039")
DETAIL_TILES = [(x, y) for x in (3575, 3576, 3577) for y in (1632, 1633)]


def matches(shapes, features):
    """Count each original survey once, even along a clipped tile seam."""
    features = list(features)
    regions = [g for g, _ in features]
    if not features or not sh.is_valid(regions).all():
        raise ValueError("Check geometry of the detail tiles")
    ids = []
    for _, props in features:
        source = props["原典資料"]
        if not source or source[:3] != props["作成年度"]:
            raise ValueError("Unexpected source year")
        ids.append(source)
    result = [set() for _ in range(len(shapes))]
    i, j = sh.STRtree(regions).query(shapes, predicate="intersects")
    for a, b in zip(i, j):
        result[a].add(ids[b])
    return result


def classify(footprints, centers, one, five):
    """The whole footprint can meet more than one survey in either index."""
    a = matches(footprints, one)
    b = matches(footprints, five)
    p = matches(centers, one)
    q = matches(centers, five)
    records = []
    for left, right, first, second in zip(a, b, p, q, strict=True):
        union = left | right
        if (
            not first
            or not second
            or not first <= left
            or not second <= right
            or not union <= set(SOURCES)
        ):
            raise ValueError("Revisit uncovered or newly mapped surveys")
        records.append(
            (
                int(union == {SOURCES[0]}),
                int(union == {SOURCES[1]}),
                int(len(union) > 1),
                int(first != second),
                int(len(left) > 1),
                int(len(right) > 1),
            )
        )
    return pd.DataFrame(
        records,
        columns=[
            "only_R01H0059",
            "only_R02H0039",
            "both_surveys",
            "different_at_point",
            "both_dem1",
            "both_dem5",
        ],
    )


def mesh_assignments(footprints, points):
    r = np.floor(points.y * 120).astype(int)
    c = np.floor((points.x - 100) * 80).astype(int)
    edges = footprints.bounds
    crossing = (
        (edges.minx < 100 + c / 80)
        | (edges.maxx > 100 + (c + 1) / 80)
        | (edges.miny < r / 120)
        | (edges.maxy > (r + 1) / 120)
    )
    return [mesh3(y, x) for y, x in zip(r, c, strict=True)], crossing.astype(int)


def group_summaries(data, reviewed):
    counts = [
        "pending",
        "only_R01H0059",
        "only_R02H0039",
        "both_surveys",
        "different_at_point",
        "both_dem1",
        "both_dem5",
        "crosses_mesh",
        "under30_m2",
    ]
    keys = ["district_code", "district"]
    groups = data.groupby(keys, sort=True)[counts].sum().reset_index()
    table = reviewed[
        keys + ["height_missing", "review_tiny_missing", "await_roof_data"]
    ].merge(groups, how="outer", on=keys, validate="one_to_one")
    table[counts] = table[counts].fillna(0).astype(int)
    if not table.pending.eq(table.await_roof_data).all():
        raise ValueError("District totals disagree with the earlier review")
    table = table.drop(columns="await_roof_data")
    groups = data.groupby("mesh3", sort=True)
    grid = groups[counts].sum().reset_index()
    grid["districts"] = [
        "、".join(
            f"{name}（{n}）"
            for name, n in part.district.value_counts()
            .sort_index()
            .sort_values(ascending=False, kind="stable")
            .items()
        )
        for _, part in groups
    ]
    grid = grid.sort_values(["pending", "mesh3"], ascending=[False, True]).reset_index(
        drop=True
    )
    grid.insert(0, "rank", np.arange(len(grid)) + 1)
    grid.insert(3, "cumulative", grid.pending.cumsum())
    grid.insert(4, "cumulative_pct", (grid.cumulative * 100 / len(data)).round(2))
    for frame in (table, grid):
        if (
            frame.pending.sum() != len(data)
            or not frame[counts[1:4]].sum(axis=1).eq(frame.pending).all()
        ):
            raise ValueError("Survey totals do not partition pending roofs")
    return table, grid


def pending(source, paths):
    pa.set_cpu_count(1)
    pa.set_io_thread_count(1)
    g = gpd.read_parquet(source, use_threads=False)
    if (
        g.crs.to_epsg() != 6672
        or not g.admin_code.eq("37207").all()
        or not g.src_fid.is_unique
        or not np.isfinite(g.area_m2).all()
    ):
        raise ValueError("Expected original EPSG:6672 Higashikagawa survey")
    reviewed, _ = partition(g)
    baseline = pd.read_csv(
        ROOT / "results/districts_37207_review.csv", dtype={"district_code": str}
    )
    pd.testing.assert_frame_equal(reviewed, baseline, check_dtype=False)
    g = g[g.status.eq("height_missing") & g.area_m2.ge(1)].reset_index(drop=True)
    centers = g.representative_point()
    if not centers.within(g.geometry).all():
        raise ValueError("Invalid interior point")
    centers = centers.to_crs(6668)
    shapes = g.geometry.to_crs(6668)
    overview = paths[f"{POINTS}-5-27-12.geojson"]
    if (
        not sh.is_valid(shapes.values).all()
        or not sh.covers(
            sh.box(123.75, 31.952162238, 135, 40.97989807), shapes.values
        ).all()
    ):
        raise ValueError("Unexpected input location or geometry")
    if any(
        sh.intersects(poly, shapes.values).any() for poly, _ in polygons([overview])
    ):
        raise ValueError(
            "New GSI point coverage candidate. Check detailed availability."
        )
    layers = [
        list(polygons(paths[f"{layer}-12-{x}-{y}.geojson"] for x, y in DETAIL_TILES))
        for layer in (DEM1, DEM5)
    ]
    data = classify(shapes.values, centers.values, *layers)
    data[["district_code", "district"]] = g[["district_code", "district"]]
    data["mesh3"], data["crosses_mesh"] = mesh_assignments(shapes, centers)
    data["pending"] = 1
    data["under30_m2"] = g.area_m2.lt(30).astype(int)
    return g, data, reviewed


def run(source, paths, out):
    _, data, reviewed = pending(source, paths)
    table, grid = group_summaries(data, reviewed)
    save(table, out / "districts_37207_sources.csv")
    save(grid, out / "mesh_37207_sources.csv")
    print(len(table), "districts,", len(grid), "meshes")
    print(table.iloc[:, 2:].sum().to_string())
    print(grid.iloc[[0, 9, 20, 48]].to_string(index=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source", type=Path, default=Path("work/higashikagawa/higashikagawa.parquet")
    )
    parser.add_argument("--cache", type=Path, default=Path("work/sources"))
    parser.add_argument(
        "--fetch", action="store_true", help="Fetch missing public index files only"
    )
    parser.add_argument("--out", type=Path, default=Path("work/check"))
    args = parser.parse_args()
    run(args.source, inputs(args.cache, {"higashikagawa"}, args.fetch), args.out)
