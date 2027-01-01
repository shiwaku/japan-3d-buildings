"""Build the Higashikagawa pilot from Kagawa's 4市5町 survey and Mapterhorn Terrain."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

import mapterhorn
from solids import write_cityjson
from survey import extract_shape, kagawa

CODE = "37207"


def load_survey(src):
    if src.suffix.lower() == ".zip":
        with TemporaryDirectory() as temp:
            return load_survey(extract_shape(src, temp))
    g = kagawa(src, CODE, details=True)
    if (
        g.empty
        or g.crs.to_epsg() != 6672
        or not g.survey_year.eq(2023).fillna(False).all()
    ):
        raise ValueError("Expected the 2023 Higashikagawa survey in EPSG:6672")
    if not (g.geom_type.eq("Polygon") & g.is_valid & (g.area > 0)).all():
        raise ValueError("Check survey geometry before extrusion")
    if g.geometry.normalize().duplicated().any():
        raise ValueError("Duplicate footprints in the survey")
    if not g.source_id.str.fullmatch(r"[0-9]+").all() or not g.source_id.is_unique:
        raise ValueError("Missing or duplicate survey IDs")
    if (
        not np.array_equal(g.est_h_m.notna(), g.rule_h_m.notna())
        or (g.est_h_m - g.rule_h_m).abs().gt(0.5).any()
    ):
        raise ValueError("Check the height and storey attributes for this edition")
    g["building_id"] = f"jp-{CODE}-2023-" + g.source_id
    g["area_m2"] = g.area
    g["storeys"] = g.storeys.where(g.storeys > 0).astype("Int16")
    g["method"] = g.method.where(g.est_h_m.notna(), "missing")
    return g


def classify(g):
    """Keep the original geometry. Report screening flags separately from eligibility."""
    g["roof_m"] = g.base_m + g.est_h_m
    g["solid_ring_adjusted"] = g.roof_m.notna() & ~g.geometry.boundary.is_simple
    g["status"] = np.select(
        [g.est_h_m.isna(), g.base_m.isna()],
        ["height_missing", "ground_missing"],
        default="solid",
    )
    tiny = g.area_m2 < 1
    steep = g.ground_range_m >= g.est_h_m
    g["review"] = np.select(
        [tiny & steep, tiny, steep],
        ["small_area+terrain", "small_area", "terrain"],
        default="",
    )
    return g


def summarize(g, tile_count, count):
    solids = g[g.status.eq("solid")]
    if len(solids) != count:
        raise ValueError("Mismatch between table and solid counts")
    stats = {
        "admin_code": CODE,
        "city": "東かがわ市",
        "survey_year": 2023,
        "footprints": len(g),
        "height_missing": int(g.est_h_m.isna().sum()),
        "ground_available": int(g.base_m.notna().sum()),
        "mapterhorn_z16_tiles": tile_count,
        "solids": count,
        "solid_pct": round(count / len(g) * 100, 2),
        "solids_with_holes": int(solids.geometry.count_interior_rings().gt(0).sum()),
        "solids_with_ring_adjustment": int(solids.solid_ring_adjusted.sum()),
        "solid_review": int(solids.review.ne("").sum()),
        "solid_small_area": int(solids.area_m2.lt(1).sum()),
        "solid_relief_ge_height": int((solids.ground_range_m >= solids.est_h_m).sum()),
        "solid_height_counts_m": {
            str(int(h)): int(n)
            for h, n in solids.est_h_m.value_counts().sort_index().items()
        },
        "solid_base_min_m": round(float(solids.base_m.min()), 3),
        "solid_base_max_m": round(float(solids.base_m.max()), 3),
    }
    districts = (
        g.assign(
            solid=g.status.eq("solid"),
            height_missing=g.est_h_m.isna(),
            solid_review=g.status.eq("solid") & g.review.ne(""),
        )
        .groupby(["district_code", "district"], dropna=False)
        .agg(
            footprints=("building_id", "size"),
            height_missing=("height_missing", "sum"),
            ground_available=("base_m", "count"),
            solids=("solid", "sum"),
            solid_review=("solid_review", "sum"),
        )
        .reset_index()
    )
    districts["solid_pct"] = (districts.solids / districts.footprints * 100).round(2)
    return stats, districts


def save_json(path, data):
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def build(survey, archive, out):
    out.mkdir(exist_ok=True, parents=True)
    g = load_survey(survey)
    print("Footprints", len(g), flush=True)
    g["base_m"], g["ground_range_m"], g["ground_coverage"], tiles = mapterhorn.estimate(
        g.geometry, archive
    )
    g["ground_source"] = "Mapterhorn Terrain z16"
    classify(g)
    if not g.ground_coverage.eq(1).all():
        raise ValueError(
            "Incomplete DEM coverage for this pilot, check the input archive"
        )
    g.to_parquet(
        out / "higashikagawa.parquet",
        index=False,
        compression="zstd",
        schema_version="1.0.0",
    )
    n = write_cityjson(g, out / "higashikagawa.city.json")
    stats, districts = summarize(g, len(tiles), n)
    save_json(out / "terrain-sha256.json", dict(sorted(tiles.items())))
    save_json(out / "higashikagawa.json", stats)
    districts.to_csv(
        out / "districts_37207.csv",
        index=False,
        encoding="utf-8-sig",
        lineterminator="\n",
    )
    review = g.loc[
        g.status.eq("solid") & g.review.ne(""),
        [
            "building_id",
            "district",
            "usage_local",
            "area_m2",
            "est_h_m",
            "base_m",
            "roof_m",
            "ground_range_m",
            "review",
        ],
    ]
    review.round(5).to_csv(out / "review.csv", index=False, encoding="utf-8-sig")
    print(json.dumps(stats, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("survey", type=Path, help="Kagawa 4市5町 ZIP or extracted SHP")
    parser.add_argument(
        "terrain", type=Path, help="Mapterhorn Terrain 6-55-25.pmtiles or local subset"
    )
    parser.add_argument("--out", type=Path, default=Path("work/higashikagawa"))
    args = parser.parse_args()
    build(args.survey, args.terrain, args.out)
