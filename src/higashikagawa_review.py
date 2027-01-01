"""Recheck flagged source shapes and partition unresolved Higashikagawa heights."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

import geopandas as gpd
import numpy as np
import pyogrio
import shapely as sh

from survey import extract_shape


def verify_source(source, flagged):
    if source.suffix.lower() == ".zip":
        with TemporaryDirectory() as tmp:
            return verify_source(extract_shape(source, tmp), flagged)
    if flagged.empty:
        return
    ids = flagged.src_fid.to_list()
    raw = pyogrio.read_dataframe(
        source, fids=ids, fid_as_index=True, use_arrow=True
    ).loc[ids]
    attrs = {
        "ID": "source_id",
        "市町番号": "admin_code",
        "調査区番号": "district_code",
        "調査年": "survey_year",
        "地上階数": "storeys",
        "建物高さ1": "attr_h_m",
    }
    for original, col in attrs.items():
        if not np.array_equal(
            raw[original].astype(str).to_numpy(), flagged[col].astype(str).to_numpy()
        ):
            raise ValueError(f"Source mismatch in {original}")
    if (
        raw.crs != flagged.crs
        or not sh.equals_exact(
            raw.geometry.to_numpy(), flagged.geometry.to_numpy(), tolerance=0
        ).all()
    ):
        raise ValueError("Source footprint mismatch")


def partition(g):
    """No roof observations are available in this edition. Preserve null heights."""
    missing = g.status.eq("height_missing")
    solid = g.status.eq("solid")
    if not (missing | solid).all() or not missing.equals(g.est_h_m.isna()):
        raise ValueError(
            "This audit requires complete ground and the original survey heights"
        )
    if not (
        g.loc[missing, "storeys"].isna().all() and g.loc[missing, "roof_m"].isna().all()
    ):
        raise ValueError("Revisit missing-height inputs")
    tiny = g.area_m2.lt(1)
    steep = g.ground_range_m.ge(g.est_h_m)
    held = solid & (tiny | steep)
    if not held.equals(solid & g.review.ne("")):
        raise ValueError("Recheck solid flags against the current criteria")
    decisions = g[["district_code", "district"]].copy()
    decisions["height_missing"] = missing
    decisions["fill_candidate"] = False
    decisions["review_tiny_missing"] = missing & tiny
    decisions["await_roof_data"] = missing & ~tiny
    decisions["solid_without_flag"] = solid & ~held
    decisions["hold_tiny_solid"] = solid & tiny
    decisions["hold_terrain_solid"] = solid & ~tiny & steep
    result = (
        decisions.groupby(["district_code", "district"], sort=True).sum().reset_index()
    )
    if result.iloc[:, 3:].to_numpy().sum() != len(g):
        raise ValueError("District decisions do not partition all footprints")
    return result, g.loc[held].copy()


def run(survey, work, out):
    g = gpd.read_parquet(work / "higashikagawa.parquet", use_threads=False)
    if (
        g.crs.to_epsg() != 6672
        or not g.admin_code.eq("37207").all()
        or not g.src_fid.is_unique
    ):
        raise ValueError(
            "Expected original Higashikagawa survey identifiers and EPSG:6672"
        )
    result, flagged = partition(g)
    verify_source(survey, flagged)
    out.mkdir(exist_ok=True, parents=True)
    result.to_csv(
        out / "districts_37207_review.csv",
        index=False,
        encoding="utf-8-sig",
        lineterminator="\n",
    )
    print("Source geometry and properties verified:", len(flagged))
    print(result.iloc[:, 2:].sum().to_string())


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("survey", type=Path)
    p.add_argument("--work", type=Path, default=Path("work/higashikagawa"))
    p.add_argument("--out", type=Path, default=Path("work/check"))
    args = p.parse_args()
    run(args.survey, args.work, args.out)
