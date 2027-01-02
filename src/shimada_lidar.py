"""Compare VIRTUAL SHIZUOKA and storey heights on the same Shimada survey footprints."""

import argparse
import re
import time
from collections import Counter
from pathlib import Path
from zipfile import ZipFile

import geopandas as gpd
import laspy
import numpy as np
import pandas as pd
import pyarrow as pa
import shapely as sh

from fetch_shimada_lidar import FOLDER, TILES, source_url
from summary import metrics


def tile_bounds(tile):
    """400 x 300 m sheet in EPSG:6676. Coordinates are east, north."""
    if not re.fullmatch(r"08OD[0-9]{4}", tile):
        raise ValueError(f"Expected a level 500 sheet in 08OD: {tile}")
    row, col, subrow, subcol = map(int, tile[4:])
    left = -40000 + 400 * (10 * col + subcol)
    top = -120000 - 300 * (10 * row + subrow)
    return np.array([left, top - 300, left + 400, top])


def read_footprints(path):
    cols = [
        "geometry",
        "admin_code",
        "source_id",
        "storeys",
        "est_h_m",
        "geom_ok",
        "base_m",
        "ground_coverage",
        "ground_range_m",
        "pair_ok",
        "ref_valid",
        "height_type",
        "gml_id",
        "ref_h_m",
        "use_main",
        "method",
        "iou",
    ]
    g = gpd.read_parquet(path, columns=cols, use_threads=False)
    if (
        g.crs is None
        or g.crs.to_epsg() != 6676
        or not g.admin_code.eq("22209").all()
        or not g.method.eq("shimada_storeys_kagawa_coeff").all()
        or not g.source_id.is_unique
        or g.source_id.isna().any()
    ):
        raise ValueError("Expected Shimada survey polygons, unique IDs and EPSG:6676")
    return g


def samples(polygons, chunks):
    """Intersect successive batches, preserving holes and keeping only in-polygon Zs."""
    tree = sh.STRtree(polygons)
    values = [[] for _ in polygons]
    ground = np.zeros(len(polygons), dtype=np.int64)
    classes = Counter()
    dropped = 0
    for pts in chunks:
        c = np.asarray(pts.classification)
        classes.update(dict(enumerate(np.bincount(c).tolist())))
        ok = ~np.asarray(pts.withheld, dtype=bool) & (c != 7) & (c != 18)
        dropped += len(c) - int(ok.sum())
        xy = sh.points(np.asarray(pts.x)[ok], np.asarray(pts.y)[ok])
        pt, poly = tree.query(xy, predicate="within")
        if len(poly):
            # Each point belongs to every containing footprint. Boundaries are excluded.
            order = np.argsort(poly, kind="stable")
            z = np.asarray(pts.z)[ok][pt[order]]
            # Empty inner buffers are not indexed. Query IDs still refer to input rows.
            ground += np.bincount(poly[c[ok][pt] == 2], minlength=len(polygons))
            keys, start = np.unique(poly[order], return_index=True)
            for i, part in zip(keys, np.split(z, start[1:])):
                values[i].append(part)
        time.sleep(0.01)
    rows = []
    for zs, count2 in zip(values, ground):
        if zs:
            z = np.concatenate(zs)
            q = np.quantile(z, [0.25, 0.50, 0.75])
            rows.append((len(z), q[1], q[2] - q[0], count2 / len(z)))
        else:
            rows.append((0, np.nan, np.nan, np.nan))
    return (
        pd.DataFrame(
            rows, columns=["point_count", "lp_roof_m", "iqr_m", "ground_fraction"]
        ),
        {i: n for i, n in classes.items() if n},
        dropped,
    )


def read_tile(archive, tile, polygons):
    return read_original(archive, tile, polygons, tile_bounds(tile), source_url(tile))


def read_original(archive, tile, polygons, expected_bounds, url):
    """Read one pinned original LAS, checking the sheet independently of the LAS header."""
    with ZipFile(archive) as z:
        las = [i for i in z.infolist() if i.filename.lower().endswith(".las")]
        if len(las) != 1 or Path(las[0].filename).stem.upper() != tile:
            raise ValueError(f"Check the archived LAS name in {archive}")
        with (
            z.open(las[0]) as stream,
            laspy.open(stream, closefd=False, read_evlrs=False) as f,
        ):
            header = f.header
            crs = header.parse_crs()
            if crs is not None and crs.to_epsg() != 6676:
                raise ValueError(f"Unexpected point CRS in {tile}: {crs}")
            # These original tiles have no CRS tag. Check their extent against the
            # published national grid and the coordinate system documented by AIGID.
            bbox = np.r_[header.mins[:2], header.maxs[:2]]
            if not np.allclose(bbox, expected_bounds, atol=0.05, rtol=0):
                raise ValueError(f"Point bounds disagree with {tile}: {bbox}")
            obs, classes, dropped = samples(polygons, f.chunk_iterator(65536))
            if sum(classes.values()) != header.point_count:
                raise ValueError(f"Incomplete LAS in {tile}")
            while stream.read(65536):
                pass  # Force ZIP CRC verification, including any LAS trailer.
            record = {
                "tile": tile,
                "points": header.point_count,
                "dropped": dropped,
                "class_counts": "|".join(
                    f"{i}={n}" for i, n in sorted(classes.items())
                ),
                "zip_bytes": archive.stat().st_size,
                "las_crc32": f"{las[0].CRC:08x}",
                "las_created": str(header.creation_date),
                "url": url,
            }
    return obs, record


def estimate(observations, area, base, coverage, relief):
    """This step sees neither PLATEAU heights nor survey storeys."""
    out = observations.copy()
    out["density"] = out.point_count / area
    height = out.lp_roof_m - base
    out["lp_status"] = np.select(
        [
            out.point_count < 10,
            (coverage != 1) | ~np.isfinite(base),
            ~np.isfinite(height),
            height <= 0,
        ],
        ["too_few_points", "incomplete_ground", "no_estimate", "nonpositive"],
        default="estimated",
    )
    out["lp_h_m"] = height.where(out.lp_status.eq("estimated"))
    out["review"] = review_flags(out, relief).any(axis=1) & out.lp_h_m.notna()
    return out


def review_flags(obs, relief):
    return pd.DataFrame(
        {
            "low": obs.lp_h_m < 2,
            "wide": obs.iqr_m > 5,
            "sparse": obs.density < 2,
            "ground": obs.ground_fraction >= 0.5,
            "slope": relief > 5,
        }
    )


def compare(g):
    g = g.copy()
    # Do not reuse use_main to select missing-storey buildings. It requires a storey estimate.
    g["ref_ok"] = (
        g.pair_ok & g.ref_valid & g.height_type.eq("2") & np.isfinite(g.ref_h_m)
    )
    ids = g.loc[g.ref_ok, "gml_id"]
    if ids.isna().any() or not ids.is_unique:
        raise ValueError("Repeated or missing reference ID")
    if not g.est_h_m.isna().equals(g.storeys.isna()):
        raise ValueError("Check survey missing storeys")
    if not (g.use_main == (g.ref_ok & g.est_h_m.notna())).all():
        raise ValueError("Inconsistent main sample")
    g["common"] = g.ref_ok & g.est_h_m.notna() & g.lp_h_m.notna()
    g["fill"] = g.est_h_m.isna() & g.lp_h_m.notna()
    g["lp_error"] = (g.lp_h_m - g.ref_h_m).where(g.ref_ok)
    g["storey_error"] = (g.est_h_m - g.ref_h_m).where(g.ref_ok)
    return g


def summarize(g):
    counts, scores = [], []
    for tile, data in [("all", g), *g.groupby("tile", sort=True)]:
        fill = data["fill"]
        known = data.est_h_m.notna()
        paired = data.common
        supported = fill & data.ref_ok
        counts.append(
            {
                "tile": tile,
                "footprints": len(data),
                "storeys_known": int(known.sum()),
                "lp_estimated": int(data.lp_h_m.notna().sum()),
                "common": int(paired.sum()),
                "storeys_missing": int((~known).sum()),
                "filled": int(fill.sum()),
                "filled_review": int((fill & data.review).sum()),
                "filled_checked": int(supported.sum()),
                "unfilled": int((~known & ~fill).sum()),
                "lp_wins": int(
                    (
                        paired & (data.lp_error.abs() < data.storey_error.abs() - 1e-8)
                    ).sum()
                ),
            }
        )
        for group, estimate_name, mask, error in (
            ("common", "storeys", paired, data.storey_error),
            ("common", "lidar", paired, data.lp_error),
            ("missing", "lidar", supported, data.lp_error),
            ("missing_no_review", "lidar", supported & ~data.review, data.lp_error),
        ):
            if mask.any():
                scores.append(
                    {
                        "tile": tile,
                        "group": group,
                        "method": estimate_name,
                        **metrics(error[mask]),
                    }
                )
    return pd.DataFrame(counts), pd.DataFrame(scores)


def run(grid, original, work, out):
    pa.set_cpu_count(1)
    pa.set_io_thread_count(1)
    survey = read_footprints(grid)
    frames, manifest = [], []
    for tile in TILES:
        rect = sh.box(*tile_bounds(tile))
        target = survey.loc[
            survey.geom_ok & sh.covered_by(survey.geometry.array, rect)
        ].copy()
        if target.empty:
            raise ValueError(f"No survey footprints inside {tile}")
        target.reset_index(drop=True, inplace=True)
        target["tile"] = tile
        obs, meta = read_tile(original / f"{tile}.zip", tile, target.geometry.array)
        lp = estimate(
            obs,
            target.area,
            target.base_m,
            target.ground_coverage,
            target.ground_range_m,
        )
        frames.append(target.join(lp))
        manifest.append(meta)
        print(
            tile,
            meta["points"],
            meta["class_counts"],
            lp.lp_status.value_counts().to_dict(),
            flush=True,
        )
    g = compare(pd.concat(frames, ignore_index=True))
    if not g.source_id.is_unique:
        raise ValueError("A survey footprint is in more than one tile")
    counts, scores = summarize(g)
    work.mkdir(exist_ok=True, parents=True)
    out.mkdir(exist_ok=True, parents=True)
    g.to_parquet(
        work / "shimada_lidar.parquet",
        index=False,
        compression="zstd",
        schema_version="1.0.0",
    )
    for name, frame in [
        ("coverage", counts),
        ("metrics", scores),
        ("tiles", pd.DataFrame(manifest)),
    ]:
        frame.round(6).to_csv(
            out / f"shimada_lidar_{name}.csv",
            index=False,
            encoding="utf-8-sig",
            lineterminator="\n",
        )
    print(counts.to_string(index=False))
    print(scores.round(4).to_string(index=False))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("grid", type=Path, help="grid_22209.parquet from shimada_ground.py")
    p.add_argument("--original", type=Path, default=FOLDER)
    p.add_argument("--work", type=Path, default=FOLDER.parent)
    p.add_argument("--out", type=Path, default=FOLDER.parent)
    a = p.parse_args()
    run(a.grid, a.original, a.work, a.out)
