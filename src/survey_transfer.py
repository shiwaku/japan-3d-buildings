"""Evaluate Munakata and Chino storeys using separate FLATEAU V2 references."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb
import geopandas as gpd
import numpy as np
import pandas as pd
import pyarrow as pa
import pyogrio
import shapely as sh

from chino_survey import read_chino
from source_index import SURVEY_INDEX, inputs, save
from summary import compare_floors
from survey import best_scores, extract_shape, kagawa_rule, repair

REFERENCES = {"40220": (2020, 6670), "20214": (2023, 6676)}
SURVEYS = {
    "40220": {2017: ("40220-h29.zip", 2444), 2022: ("40220-r4.zip", 6670)},
    "20214": {2021: ("20214.kmz", 4326)},
}


def load_reference(paths, city):
    """Require one quality row per footprint and the correct geometry-derived height."""
    edition, epsg = REFERENCES[city]
    props = json.loads(paths[f"{city}-item.json"].read_bytes())["properties"]
    if (
        props["plateau:jis_code"] != city
        or props["plateau:fiscal_year"] != edition
        or props["plateau:spec_version"] != "v4"
    ):
        raise ValueError("Unexpected FLATEAU edition")
    expected = props["plateau:building_count"]
    flat = str(paths[f"{city}.parquet"])
    quality = str(paths[f"{city}-quality.parquet"])
    with duckdb.connect(
        ":memory:", config={"threads": 1, "memory_limit": "128MB"}
    ) as db:
        db.execute("SET enable_progress_bar=false")
        geo = db.execute(
            "SELECT value FROM parquet_kv_metadata(?) WHERE key='geo'", [flat]
        ).fetchone()
        crs = json.loads(geo[0])["columns"]["GEOM"]["crs"]["id"]
        if crs != {"authority": "EPSG", "code": 6668}:
            raise ValueError("Unexpected FLATEAU CRS")
        for path in (flat, quality):
            counts = db.execute(
                """
                SELECT count(*), count(distinct gml_id),
                       count(*) FILTER (WHERE city_code=?)
                FROM read_parquet(?)""",
                [city, path],
            ).fetchone()
            if counts != (expected, expected, expected):
                raise ValueError(
                    "Wrong municipality, truncated file or duplicate gml_id"
                )
        rows = db.execute(
            """
            SELECT f.cal_height_m::DOUBLE AS ref_h_m,
                abs(f.cal_zmax_m - f.cal_zmin_m - f.cal_height_m) AS delta,
                q.lod1_height_type_code AS height_type, q.lod1_height_type AS height_label,
                q.geometry_src_desc_code AS shape_source,
                contains(q.thematic_src_desc, '都市計画基礎調査') AS survey_in_sources,
                f.storeys_above_ground AS ref_storeys, st_aswkb(f.geom) AS wkb
            FROM read_parquet(?) f JOIN read_parquet(?) q
                USING (city_code, gml_id, source_filename)
            ORDER BY f.gml_id""",
            [flat, quality],
        ).fetchdf()
    if (
        len(rows) != expected
        or not rows.delta.le(0.01).all()
        or not np.isfinite(rows.ref_h_m).all()
        or not rows.ref_h_m.gt(0).all()
        or not rows.height_type.isin(["0", "2"]).all()
        or not rows.height_label.eq(
            rows.height_type.map(
                {"0": "取得不可のため一律値（3m）", "2": "点群から取得_中央値"}
            )
        ).all()
        or not rows.shape_source.isin(["201", "000"]).all()
        or not rows.survey_in_sources.fillna(False).all()
        or not rows.loc[rows.height_type.eq("0"), "ref_h_m"].eq(3).all()
    ):
        raise ValueError("Review FLATEAU quality or height definitions")
    geom = sh.from_wkb([bytes(v) for v in rows.pop("wkb")])
    ref = gpd.GeoDataFrame(
        rows.drop(columns=["delta", "height_label", "survey_in_sources"]),
        geometry=geom,
        crs=6668,
    )
    return repair(ref.to_crs(epsg))


def read_munakata(path, year, epsg):
    names = ["CITY_CD", "KAISUU"]
    if year == 2022:
        names.extend(["TAKASA_CD", "KAISUU_U"])
    with TemporaryDirectory() as tmp:
        g = pyogrio.read_dataframe(
            extract_shape(path, tmp),
            columns=names,
            encoding="cp932",
            use_arrow=False,
        )
    if (
        g.crs.to_epsg() != epsg
        or not g.CITY_CD.eq(220).all()
        or g.geometry.isna().any()
        or not g.geom_type.eq("Polygon").all()
        or not g.KAISUU.between(1, 15).all()
    ):
        raise ValueError("Unexpected municipality, geometry or storey values")
    return g.rename(columns={"KAISUU": "storeys"})


def load_local(paths, city, year):
    filename, epsg = SURVEYS[city][year]
    if city == "20214":
        g = read_chino(paths[filename])
    else:
        g = read_munakata(paths[filename], year, epsg)
    g = g.to_crs(REFERENCES[city][1])
    g["rule_h_m"] = kagawa_rule(g.storeys)
    g["geom_ok"] = g.geometry.is_valid & ~g.geometry.is_empty & g.area.gt(0)
    g["tiny"] = g.area.lt(1)
    g["duplicate"] = pd.Series(sh.to_wkb(sh.normalize(g.geometry.values))).duplicated(
        keep=False
    )
    return g


def classify(pairs):
    """Exclusive categories. The height source, not a 3 m threshold, controls eligibility."""
    return np.select(
        [
            ~pairs.geom_ok,
            pairs.duplicate,
            pairs.tiny,
            pairs.iou.isna(),
            ~(pairs.mutual.eq(True) & pairs.iou.ge(0.8) & pairs.other_iou.lt(0.5)),
            pairs.height_type.eq("0"),
            pairs.height_type.eq("2"),
        ],
        [
            "invalid",
            "duplicate",
            "under_1m2",
            "no_overlap",
            "weak_or_ambiguous",
            "uniform_3m",
            "eligible",
        ],
        default="unknown",
    )


def pair(local, ref):
    # Include the default heights in the geometric competition before exclusion.
    links = best_scores(local, ref)
    by_id = links.set_index("i")
    pairs = local[["storeys", "rule_h_m", "geom_ok", "duplicate", "tiny"]].join(by_id)
    pairs = pairs.join(
        ref[["height_type", "ref_h_m", "ref_storeys", "shape_source"]], on="j"
    )
    pairs["decision"] = classify(pairs)
    used = pairs.loc[pairs.decision.eq("eligible")]
    if "unknown" in set(pairs.decision) or not used.j.is_unique:
        raise ValueError("Bad source flag or ambiguous reference")
    return pairs


def summarize(city, year, pairs, train, *, group):
    edition = REFERENCES[city][0]
    counts = pairs.decision.value_counts()
    sample = pairs[pairs.decision == "eligible"]
    same = sample.ref_storeys.gt(0).fillna(False)
    audit = {
        "city_code": city,
        "survey_year": year,
        "reference_fy": edition,
        "input_group": group,
        "total": len(pairs),
        **{
            name: int(counts.get(name, 0))
            for name in (
                "invalid",
                "duplicate",
                "under_1m2",
                "no_overlap",
                "weak_or_ambiguous",
                "uniform_3m",
                "eligible",
            )
        },
        "point_based_at_3m": int(sample.ref_h_m.eq(3).sum()),
        "point_based_at_2m": int(sample.ref_h_m.eq(2).sum()),
        "eligible_iou_ge_095": int(sample.iou.ge(0.95).sum()),
        "median_reference_m": round(float(sample.ref_h_m.median()), 3),
        "reference_shape_survey": int(sample.shape_source.eq("201").sum()),
        "reference_shape_basic_or_public": int(sample.shape_source.eq("000").sum()),
        "with_reference_storeys": int(same.sum()),
        "same_storeys": int((same & sample.storeys.eq(sample.ref_storeys)).sum()),
    }
    metrics = []
    if group == "zero_storeys":
        return audit, metrics
    for label, subset in [
        ("all", sample),
        ("one", sample[sample.storeys == 1]),
        ("two", sample[sample.storeys == 2]),
        ("three_plus", sample[sample.storeys >= 3]),
        ("iou_ge_095", sample[sample.iou >= 0.95]),
        ("survey_shape", sample[sample.shape_source == "201"]),
        ("basic_or_public_shape", sample[sample.shape_source == "000"]),
    ]:
        if subset.empty or (label.endswith("_shape") and len(subset) == len(sample)):
            continue
        for row in compare_floors(train, subset, city_code=city):
            metrics.append(
                {"survey_year": year, "reference_fy": edition, "group": label, **row}
            )
    return audit, metrics


def size_sensitivity(city, year, group, part, areas):
    for label, choose in [
        ("under_30", areas.lt(30)),
        ("30_to_100", areas.ge(30) & areas.lt(100)),
        ("100_plus", areas.ge(100)),
    ]:
        selected = part.loc[choose]
        if selected.empty:
            continue
        kept = selected[selected.decision.eq("eligible")]
        yield {
            "city_code": city,
            "survey_year": year,
            "input_group": group,
            "area_m2": label,
            "inputs": len(selected),
            "eligible": len(kept),
            "eligible_iou_ge_090": int(kept.iou.ge(0.90).sum()),
            "eligible_iou_ge_095": int(kept.iou.ge(0.95).sum()),
            "reference_shape_survey": int(kept.shape_source.eq("201").sum()),
            "median_iou": kept.iou.median() if len(kept) else None,
            "point_based_at_2m": int(kept.ref_h_m.eq(2).sum()),
            "median_reference_m": kept.ref_h_m.median() if len(kept) else None,
        }


def run(paths, takamatsu, out):
    pa.set_cpu_count(1)
    pa.set_io_thread_count(1)
    source = pd.read_parquet(
        takamatsu,
        columns=["use_main", "storeys", "ref_h_m", "gml_id"],
        use_threads=False,
    )
    train = source[source.use_main]
    if len(train) != 80631 or train.gml_id.isna().any() or not train.gml_id.is_unique:
        raise ValueError("Use the published Takamatsu comparison sample")
    audits, stats, sizes = [], [], []
    for city, editions in SURVEYS.items():
        ref = load_reference(paths, city)
        print(
            city,
            "reference codes:",
            ref.height_type.value_counts().to_dict(),
            flush=True,
        )
        shared = []
        for year in editions:
            g = load_local(paths, city, year)
            pairs = pair(g, ref)
            shared.append(
                set(pairs.loc[pairs.decision.eq("eligible"), "j"].astype(int))
            )
            for group, part in [
                ("known_storeys", pairs[pairs.storeys > 0]),
                ("zero_storeys", pairs[pairs.storeys == 0]),
            ]:
                if part.empty:
                    continue
                audit, metrics = summarize(city, year, part, train, group=group)
                if city == "40220" and year == 2022:
                    audit["height_code_distinct"] = int(g.TAKASA_CD.nunique())
                    audit["kaisuu_u_positive"] = int(g.KAISUU_U.gt(0).sum())
                if city == "20214":
                    audit["basement_positive"] = int(
                        g.loc[part.index, "basement"].gt(0).sum()
                    )
                sizes.extend(
                    size_sensitivity(city, year, group, part, g.loc[part.index].area)
                )
                audits.append(audit)
                stats.extend(metrics)
                print(audit, flush=True)
            del g, pairs, part
        if len(shared) > 1:
            for row in audits:
                if row["city_code"] == city:
                    row["reference_in_both_years"] = len(set.intersection(*shared))
        del ref
    coverage = pd.DataFrame(audits).convert_dtypes()
    scores = pd.DataFrame(stats).round(6)
    save(coverage, out / "survey_transfer_coverage.csv")
    save(pd.DataFrame(sizes).round(6), out / "survey_transfer_sizes.csv")
    save(scores, out / "survey_transfer_metrics.csv")
    print(scores[scores.group == "all"].to_string(index=False))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--takamatsu", type=Path, default=Path("work/full_37201.parquet"))
    p.add_argument("--cache", type=Path, default=Path("work/sources"))
    p.add_argument(
        "--fetch", action="store_true", help="Fetch missing survey and reference files"
    )
    p.add_argument("--out", type=Path, default=Path("work/check"))
    args = p.parse_args()
    run(
        inputs(args.cache, {"munakata", "chino"}, args.fetch, index=SURVEY_INDEX),
        args.takamatsu,
        args.out,
    )
