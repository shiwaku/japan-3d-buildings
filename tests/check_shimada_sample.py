"""Optional check on real Shimada data by direct per-polygon queries, without an STRtree."""

import argparse
import time
from pathlib import Path
from zipfile import ZipFile

import geopandas as gpd
import laspy
import numpy as np
import pyarrow as pa
import shapely as sh


def direct(archive, geoms):
    elevations = {key: [] for key in geoms}
    bounds = {key: poly.bounds for key, poly in geoms.items()}
    with (
        ZipFile(archive) as z,
        z.open(z.namelist()[0]) as fp,
        laspy.open(fp, closefd=False, read_evlrs=False) as reader,
    ):
        for chunk in reader.chunk_iterator(131072):
            x, y = np.asarray(chunk.x), np.asarray(chunk.y)
            cls = np.asarray(chunk.classification)
            valid = (np.asarray(chunk.withheld) == 0) & (cls != 7) & (cls != 18)
            for key, poly in geoms.items():
                a, b, c, d = bounds[key]
                pick = valid & (x >= a) & (x <= c) & (y >= b) & (y <= d)
                if pick.any():
                    ok = sh.contains_xy(poly, x[pick], y[pick])
                    elevations[key].append(np.asarray(chunk.z)[pick][ok])
            time.sleep(0.01)
    return {
        key: np.concatenate(v) if v else np.empty(0) for key, v in elevations.items()
    }


def check(work, ref):
    pa.set_cpu_count(1)
    pa.set_io_thread_count(1)
    g = gpd.read_parquet(work / "shimada_lidar.parquet", use_threads=False).set_index(
        "source_id"
    )
    worst = g.loc[g.common, "lp_error"].abs().idxmax()
    ref_id = g.loc[worst, "gml_id"]
    matched = (
        gpd.read_parquet(
            ref,
            columns=["geometry", "ref_roof_m", "survey1_src", "height_type"],
            filters=[("gml_id", "=", ref_id)],
            use_threads=False,
        )
        .to_crs(6676)
        .iloc[0]
    )
    n = 0
    for tile, part in g.groupby("tile"):
        common = part.loc[part.common, "lp_error"].abs()
        ids = {
            common.idxmin(),
            common.idxmax(),
            part.loc[part.ref_ok & part["fill"], "lp_error"].abs().idxmax(),
            part.loc[part["fill"], "lp_h_m"].idxmin(),
            *part.index[part.lp_h_m.isna()],
        }
        geom = {i: part.loc[i, "geometry"] for i in ids}
        if worst in ids:
            geom["reference"] = matched.geometry
        values = direct(work / "original" / (tile + ".zip"), geom)
        for i in ids:
            z = values[i]
            if len(z) != part.loc[i, "point_count"]:
                raise ValueError(f"Point count mismatch on {i}")
            if len(z):
                np.testing.assert_allclose(
                    np.median(z), part.loc[i, "lp_roof_m"], atol=1e-8, rtol=0
                )
            n += 1
        if worst in ids:
            print(
                "Largest discrepancy:",
                tile,
                worst,
                "LOD1 roof",
                matched.ref_roof_m,
                "survey source",
                matched.survey1_src,
                "height type",
                matched.height_type,
            )
            for key in (worst, "reference"):
                z = values[key]
                print(
                    key,
                    "points",
                    len(z),
                    "quartiles",
                    np.quantile(z, [0.25, 0.5, 0.75]),
                )
    print(f"Verified count and median for {n} survey footprints")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ref", type=Path, help="Shimada reference from reference.py")
    parser.add_argument("--work", type=Path, default=Path("work/shimada_lp"))
    args = parser.parse_args()
    check(args.work, args.ref)
