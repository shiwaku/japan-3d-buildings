"""Three study areas. Compare to PLATEAU point-median heights only."""

import argparse
import csv
from pathlib import Path
from time import sleep

import numpy as np
import pandas as pd
import pyarrow as pa
import shapely as sh
from scipy.ndimage import map_coordinates

from paired_inputs import sources
from shimada_ground import ground_range, read_tile
from shimada_lidar import estimate, read_original, review_flags
from source_index import ROOT
from summary import metrics
from virtual_index import asset, bounds
from virtual_mesh import (
    BATCH,
    PILOTS,
    classify,
    connect,
    metadata,
    municipalities,
    project,
    quality_summary,
    validate_data,
)


def inputs(cache, fetch):
    names = {"flateau-cities.json"}
    for code in PILOTS:
        names.update(
            code + suffix
            for suffix in ("-item.json", "-lod0.parquet", "-quality.parquet")
        )
    names.update(
        f"{t}-{layer}.zip" for t in PILOTS.values() for layer in ("Grid", "Original")
    )
    files = sources(cache, {"shizuoka", "quality", "lidar"}, fetch, names=names)
    if files.keys() != names:
        raise ValueError("Incomplete point pilot inputs")
    return files


def footprints(db, path, quality, tile):
    """Keep edge neighbours for checking intersections, never for estimating heights."""
    cur = db.execute(
        """SELECT ST_AsWKB(l.GEOM), q.lod1_height_type_code, l.cal_height_m,
        l.cal_zmax_m, l.cal_zmin_m, l.measured_height, l.gml_id
        FROM read_parquet(?) l JOIN read_parquet(?) q
        USING (city_code, gml_id, source_filename)""",
        [str(path), str(quality)],
    )
    shapes, info, neighbours = [], [], []
    extent = sh.box(*bounds(tile))
    while rows := cur.fetchmany(BATCH):
        a = project(r[0] for r in rows)
        target = classify(a) == tile
        shapes.extend(a[target])
        info.extend(rows[i][1:] for i in np.flatnonzero(target))
        neighbours.extend(a[~target & sh.is_valid(a) & sh.intersects(a, extent)])
        sleep(0.01)
    outer = np.asarray(shapes, dtype=object)
    check_overlaps(outer, neighbours)
    data = pd.DataFrame(
        info,
        columns=[
            "kind",
            "model_m",
            "model_roof_m",
            "model_base_m",
            "attribute_m",
            "feature",
        ],
    )
    if (
        data.empty
        or data.feature.isna().any()
        or not data.feature.is_unique
        or not data.kind.isin(["0", "2"]).all()
        or not np.isfinite(data.model_m).all()
        or data.model_m.le(0).any()
        or not np.allclose(
            data.model_m, data.model_roof_m - data.model_base_m, atol=0.001, rtol=0
        )
        or not np.allclose(
            data.loc[data.kind.eq("0"), "model_m"], 3, atol=0.001, rtol=0
        )
    ):
        raise ValueError("Unexpected model or source height code")
    data["reference_m"] = data.model_m.where(data.kind.eq("2"))
    return outer, data[
        ["kind", "reference_m", "model_roof_m", "model_base_m", "attribute_m"]
    ]


def check_overlaps(outer, neighbours):
    all_shapes = np.concatenate((outer, np.asarray(neighbours, dtype=object)))
    i, j = sh.STRtree(all_shapes).query(outer, predicate="intersects")
    other = i != j
    if (sh.area(sh.intersection(outer[i[other]], all_shapes[j[other]])) > 0.01).any():
        raise ValueError("Check overlapping polygons before sampling")


def ground(outer, grid, tile):
    x0, _, _, y1 = bounds(tile)
    points, index = sh.get_coordinates(
        sh.segmentize(sh.boundary(outer), max_segment_length=1.0), return_index=True
    )
    xx = (points[:, 0] - x0) * 2 - 0.5
    yy = (y1 - points[:, 1]) * 2 - 0.5
    if not ((xx >= 0) & (xx <= 799) & (yy >= 0) & (yy <= 599)).all():
        raise ValueError("Boundary sampling would use an adjacent sheet")
    z = map_coordinates(grid, [yy, xx], order=1, mode="constant", cval=np.nan)
    return ground_range(z, index, len(outer))


def candidates(full, core, area, base, relief, coverage):
    """No reference information is available during estimation or flagging."""
    out = estimate(full, area, base, coverage, relief)
    out["area_m2"] = area
    ok = out.lp_h_m.notna()
    out["shift_m"] = (core.lp_roof_m - full.lp_roof_m).where(
        ok & core.point_count.ge(10)
    )
    flags = review_flags(out, relief)
    for name, col in flags.items():
        out[name] = ok & col
    out["boundary"] = out.shift_m.abs() > 1
    out["review"] = out.review | out.boundary
    out["untested"] = ok & out.shift_m.isna()
    out["screened"] = ok & ~out.review & ~out.untested
    return out


def sample(db, files, code, city, link, row):
    tile = PILOTS[code]
    total = metadata(files, code, city, link)
    path = files[code + "-lod0.parquet"][0]
    quality = files[code + "-quality.parquet"][0]
    validate_data(db, path, code, total)
    quality_summary(db, path, quality, total)
    outer, model = footprints(db, path, quality, tile)
    original, grid_path = (files[tile + "-" + s + ".zip"] for s in ("Original", "Grid"))
    if (
        row["予算内最多図郭"] != tile
        or row["実測データ照合図郭"] != tile
        or len(outer) != int(row["同外形数"])
        or int(row["同取得バイト数"])
        != sum(int(f[1]["bytes"]) for f in (original, grid_path))
        or grid_path[1]["source_url"] != asset(tile, "Grid")
        or original[1]["source_url"] != asset(tile, "Original")
    ):
        raise ValueError(f"Check scope, ranking and URLs for {code}")
    left, _, _, top = bounds(tile)
    grid = read_tile(grid_path[0], left, top, expected_tile=tile)
    base, relief, coverage = ground(outer, grid, tile)
    inner = sh.buffer(outer, -0.5, join_style="mitre")
    obs, record = read_original(
        original[0],
        tile,
        np.concatenate([outer, inner]),
        bounds(tile),
        asset(tile, "Original"),
    )
    full = obs.iloc[: len(outer)]
    core = obs.iloc[len(outer) :].reset_index(drop=True)
    values = candidates(full, core, sh.area(outer), base, relief, coverage)
    result = values.join(model)
    result["base_m"] = base
    result["code"] = code
    record.update(grid_valid=int(np.isfinite(grid).sum()), grid_url=asset(tile, "Grid"))
    return result, {"code": code, "city": city, **record}, outer


def describe(data, code, source, band):
    est = data.lp_h_m.notna()
    clean = data.screened
    complete = data.reference_m.notna() & est
    delta = (data.lp_h_m - data.reference_m).where(complete)
    if (source == "fixed3" and data.reference_m.notna().any()) or (
        source == "median" and data.reference_m.isna().any()
    ):
        raise ValueError("Unexpected reference values for the cohort")
    report = {
        "code": code,
        "source": source,
        "area_m2": band,
        "buildings": len(data),
        "estimated": int(est.sum()),
        "held": int((~est).sum()),
        "review": int(data.review.sum()),
        "untested_only": int((~data.review & data.untested).sum()),
        "screened": int(clean.sum()),
        "median_height_m": data.lp_h_m.median() if est.any() else np.nan,
        "screened_median_m": data.loc[clean, "lp_h_m"].median()
        if clean.any()
        else np.nan,
    }
    for name in ("low", "wide", "sparse", "ground", "slope", "boundary", "untested"):
        report[name] = int(data[name].sum())
    for prefix, mask in [("", complete), ("screened_", complete & clean)]:
        report[prefix + "n"] = int(mask.sum())
        if mask.any():
            report.update({prefix + k: v for k, v in metrics(delta[mask]).items()})
    return report


def summarize(data, by_area=False):
    rows = []
    all_rows = pd.Series(True, index=data.index)
    groups = [("total", all_rows)]
    groups.extend((code, data.code.eq(code)) for code in sorted(data.code.unique()))
    bands = [("all", all_rows)]
    if by_area:
        bands = [
            ("under30", data.area_m2.lt(30)),
            ("30to100", data.area_m2.ge(30) & data.area_m2.lt(100)),
            ("100plus", data.area_m2.ge(100)),
        ]
    for code, which in groups:
        for label, key in [("median", "2"), ("fixed3", "0")]:
            source = which & data.kind.eq(key)
            if not source.any():
                continue
            for band, keep in bands:
                rows.append(describe(data.loc[source & keep], code, label, band))
    return pd.DataFrame(rows)


def components(data):
    """Split model differences algebraically. A common vertical offset cancels."""
    valid = data.loc[data.reference_m.notna() & data.lp_h_m.notna()].copy()
    if not valid.kind.eq("2").all():
        raise ValueError("Fixed heights cannot be reference observations")
    valid["roof_delta"] = valid.lp_roof_m - valid.model_roof_m
    valid["base_delta"] = valid.base_m - valid.model_base_m
    valid["height_delta"] = valid.lp_h_m - valid.reference_m
    valid["geometry_minus_attribute"] = valid.reference_m - valid.attribute_m
    if not np.allclose(
        valid.roof_delta - valid.base_delta, valid.height_delta, atol=0.001, rtol=0
    ):
        raise ValueError(
            "Roof and base differences do not explain the height difference"
        )
    rows = []
    for code, part in [("total", valid), *valid.groupby("code", sort=True)]:
        for field in (
            "roof_delta",
            "base_delta",
            "height_delta",
            "geometry_minus_attribute",
        ):
            sample = part[field].dropna()
            if not sample.empty:
                rows.append(
                    {
                        "code": code,
                        "quantity": field,
                        "n": len(sample),
                        "mean_m": sample.mean(),
                        "median_m": sample.median(),
                        "mean_abs_m": sample.abs().mean(),
                        "over_1cm": int(sample.abs().gt(0.01).sum()),
                    }
                )
    return pd.DataFrame(rows)


def generate(cache, out, fetch=False, map_path=None):
    pa.set_cpu_count(1)
    pa.set_io_thread_count(1)
    files = inputs(cache, fetch)
    with (ROOT / "docs/virtual-mesh.csv").open(encoding="utf-8-sig", newline="") as f:
        index = {r["市区町村コード"]: r for r in csv.DictReader(f)}
    cities = municipalities()
    groups, records, pages = [], [], {}
    with connect() as db:
        for code in PILOTS:
            data, record, outer = sample(db, files, code, *cities[code], index[code])
            if map_path:
                from virtual_map import page

                pages[code] = page(outer, data, record["tile"], record["city"])
            print(
                code,
                record["points"],
                len(data),
                data.lp_status.value_counts().to_dict(),
                flush=True,
            )
            groups.append(data)
            records.append(record)
    if map_path:
        from virtual_map import make_map

        make_map(pages, map_path)
    combined = pd.concat(groups, ignore_index=True)
    out.mkdir(parents=True, exist_ok=True)
    for name, table in [
        ("tiles", pd.DataFrame(records)),
        ("heights", summarize(combined)),
        ("components", components(combined)),
        ("areas", summarize(combined, True)),
    ]:
        table.to_csv(
            out / f"virtual-{name}.csv",
            index=False,
            lineterminator="\n",
            float_format="%.6f",
            encoding="utf-8-sig",
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=Path("work/sources/paired"))
    p.add_argument("--out", type=Path, default=Path("work/check"))
    p.add_argument("--fetch", action="store_true")
    p.add_argument("--map", type=Path, help="Optional self-contained local HTML map")
    args = p.parse_args()
    generate(args.cache, args.out, args.fetch, args.map)
