"""Small offline maps and additional audit tables for the Shimada LiDAR test."""

import argparse
import json
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pyarrow as pa
import shapely as sh
from pyproj import Transformer

from shimada_lidar import FOLDER, TILES, review_flags, tile_bounds
from summary import compare_floors, metrics


def detail(g):
    data = g.copy()
    data["area_m2"] = data.area
    data["ref_h_m"] = data.ref_h_m.where(data.ref_ok)
    data["gml_id"] = data.gml_id.where(data.ref_ok)
    checks = review_flags(data, data.ground_range_m)
    data["flags"] = ["|".join(checks.columns[x]) for x in checks.to_numpy()]
    data["use_lp"] = data.lp_h_m.notna() & ~data.review
    # Retain the original estimate. Only fill missing heights with unflagged candidates.
    data["combined_h_m"] = data.est_h_m.fillna(data.lp_h_m.where(data.use_lp))
    return data


def by_area(data):
    missing = data[data.storeys.isna()].copy()
    missing["size"] = pd.cut(
        missing.area_m2,
        [0, 30, 100, np.inf],
        labels=["under30", "30to100", "100plus"],
        right=False,
    )
    rows = []
    for size, part in missing.groupby("size", observed=True):
        delta = part.lp_error.dropna()
        rows.append(
            {
                "area_m2": size,
                "missing": len(part),
                "candidates": int(part["fill"].sum()),
                "review": int(part.review.sum()),
                "unflagged": int(part.use_lp.sum()),
                "checked": len(delta),
                "mae_m": delta.abs().mean(),
            }
        )
    return pd.DataFrame(rows)


def baselines(takamatsu, data):
    train = pd.read_parquet(
        takamatsu, columns=["storeys", "ref_h_m", "use_main"], use_threads=False
    )
    test = data[data.common].rename(columns={"est_h_m": "rule_h_m"})
    rows = compare_floors(train[train.use_main], test)
    rows.append(
        {
            "city_code": "22209",
            "method": "lidar",
            "fallback_n": 0,
            **metrics(test.lp_error),
        }
    )
    return pd.DataFrame(rows)


def path_data(shape, left, top):
    """Encode the source footprint in local sheet metres with north up, including holes."""
    rings = sh.get_rings(sh.get_parts(shape))
    parts = []
    for ring in rings:
        xy = sh.get_coordinates(ring)[:-1]
        local = (xy - (left, top)) * (1, -1)
        parts.append("M" + " ".join(f"{x:.2f},{y:.2f}" for x, y in local) + "Z")
    return "".join(parts)


def make_map(g, directory):
    wgs84 = Transformer.from_crs(6676, 4326, always_xy=True)
    pages = {}
    for name in TILES:
        x0, _, _, y0 = tile_bounds(name)
        part = g[g.tile == name].copy()
        part["path"] = [path_data(p, x0, y0) for p in part.geometry]
        columns = [
            "source_id",
            "storeys",
            "est_h_m",
            "lp_h_m",
            "ref_h_m",
            "lp_error",
            "storey_error",
            "lp_status",
            "review",
            "flags",
            "area_m2",
            "iqr_m",
            "point_count",
            "path",
        ]
        pages[name] = {
            "center": [round(v, 6) for v in wgs84.transform(x0 + 200, y0 - 150)],
            "rows": json.loads(
                pd.DataFrame(part[columns]).to_json(
                    orient="records", double_precision=6
                )
            ),
        }
    encoded = json.dumps(pages, separators=(",", ":"), allow_nan=False).replace(
        "<", "\\u003c"
    )
    template = Path(__file__).with_name("shimada_map.html").read_text(encoding="utf8")
    renderer = Path(__file__).with_name("shimada_3d.js").read_text(encoding="utf8")
    (directory / "index.html").write_text(
        template.replace("/*RENDERER*/", renderer).replace("/*DATA*/", encoded),
        encoding="utf8",
    )


def save(data, path):
    data.round(6).to_csv(path, index=False, encoding="utf-8-sig", lineterminator="\n")


def run(work, out, takamatsu):
    pa.set_cpu_count(1)
    pa.set_io_thread_count(1)
    g = detail(gpd.read_parquet(work / "shimada_lidar.parquet", use_threads=False))
    if (
        g.crs.to_epsg() != 6676
        or set(g.tile) != set(TILES)
        or not g.source_id.is_unique
    ):
        raise ValueError("Expected unique buildings on the four Shimada sheets")
    out.mkdir(exist_ok=True, parents=True)
    save(by_area(g), out / "shimada_lidar_sizes.csv")
    if takamatsu:
        save(baselines(takamatsu, g), out / "shimada_lidar_baselines.csv")
    fields = [
        "source_id",
        "tile",
        "area_m2",
        "storeys",
        "est_h_m",
        "lp_h_m",
        "lp_status",
        "base_m",
        "lp_roof_m",
        "point_count",
        "density",
        "iqr_m",
        "ground_fraction",
        "ground_range_m",
        "review",
        "flags",
        "combined_h_m",
        "ref_ok",
        "gml_id",
        "ref_h_m",
        "iou",
        "storey_error",
        "lp_error",
    ]
    save(g[fields], work / "buildings.csv")
    save(g.loc[g.storeys.isna() & ~g.use_lp, fields], work / "review.csv")
    make_map(g, work)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work", type=Path, default=FOLDER.parent)
    p.add_argument("--out", type=Path, default=FOLDER.parent)
    p.add_argument(
        "--takamatsu",
        type=Path,
        help="Optional full_37201.parquet for transfer comparison",
    )
    args = p.parse_args()
    run(args.work, args.out, args.takamatsu)
