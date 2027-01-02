"""Screen Aizuwakamatsu footprints before any estimate is used for extrusion."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd
import pyogrio
import shapely as sh

from archive_parts import aizu_layers, read_parts
from source_index import save
from survey import kagawa_rule


def read_survey(parts):
    with TemporaryDirectory() as folder:
        for extension, data in aizu_layers(parts).items():
            (Path(folder) / f"survey.{extension}").write_bytes(data)
        g = pyogrio.read_dataframe(
            Path(folder) / "survey.shp", columns=["KAISU", "MENSEKI"], use_arrow=False
        )
    if (
        g.crs.to_epsg() != 2451
        or not g.geom_type.isin(["Polygon", "MultiPolygon"]).all()
        or not np.isfinite(g.MENSEKI).all()
        or not (g.area - g.MENSEKI).abs().lt(0.001).all()
    ):
        raise ValueError("Unexpected Aizuwakamatsu survey geometry, area or CRS")
    return g


def overlap(geom, valid):
    """Flag both polygons when at least half of the smaller area overlaps."""
    mask = np.zeros(len(geom), dtype=bool)
    ids = np.flatnonzero(valid)
    shapes = geom[ids]
    tree = sh.STRtree(shapes)
    a, b = tree.query(shapes, predicate="intersects")
    left, right = a[a < b], b[a < b]
    intersection = sh.area(sh.intersection(shapes[left], shapes[right]))
    areas = sh.area(shapes)
    keep = intersection >= 0.5 * np.minimum(areas[left], areas[right])
    mask[ids[left[keep]]] = True
    mask[ids[right[keep]]] = True
    return mask


def screen(g):
    geom = g.geometry.values
    valid = sh.is_valid(geom) & (sh.area(geom) > 0)
    keys = pd.Series(sh.to_wkb(sh.normalize(geom)))
    duplicates = keys.duplicated(keep=False)
    floors = g.KAISU
    decisions = np.select(
        [
            ~valid,
            duplicates,
            g.area.lt(1),
            ~floors.between(1, 249) | (floors % 1 != 0),
            floors.ge(16),
            overlap(geom, valid),
        ],
        [
            "invalid",
            "duplicate",
            "under_1m2",
            "invalid_storeys",
            "review_16_plus",
            "overlap",
        ],
        default="candidate",
    )
    rows = pd.DataFrame({"storeys": floors, "decision": decisions})
    summary = (
        rows.groupby(["storeys", "decision"], dropna=False).size().unstack(fill_value=0)
    )
    summary = summary.reindex(
        columns=[
            "invalid",
            "duplicate",
            "under_1m2",
            "invalid_storeys",
            "review_16_plus",
            "overlap",
            "candidate",
        ],
        fill_value=0,
    )
    summary.insert(0, "inputs", summary.sum(axis=1))
    summary["kagawa_rule_if_candidate_m"] = np.where(
        summary.candidate.gt(0), kagawa_rule(summary.index), np.nan
    ).round(2)
    if summary.inputs.sum() != len(g):
        raise ValueError("Screening did not partition all input footprints")
    return summary.reset_index(), keys[duplicates].nunique()


def run(parts, out):
    g = read_survey(parts)
    summary, pairs = screen(g)
    save(summary, out / "storeys_07202.csv")
    print("Footprints", len(g), "duplicate groups", pairs)
    print(summary.iloc[:, 1:-1].sum().to_string())


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=Path("work/sources"))
    p.add_argument("--out", type=Path, default=Path("work/check"))
    p.add_argument(
        "--fetch", action="store_true", help="Fetch only Aizuwakamatsu range files"
    )
    args = p.parse_args()
    run(read_parts(args.cache, args.fetch, aizu_only=True), args.out)
