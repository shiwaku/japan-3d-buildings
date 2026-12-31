"""Compare geometry-derived heights of FLATEAU V2 with original CityGML solids by local GML ID."""

import argparse
import json
from pathlib import Path

import duckdb
import pandas as pd


def verify(flat, ref, code):
    db = duckdb.connect(":memory:")
    db.execute("SET enable_progress_bar=false")
    f = db.execute(
        "SELECT gml_id, cal_zmin_m,cal_zmax_m,cal_height_m,measured_height,storeys_above_ground FROM read_parquet(?) WHERE city_code=?",
        [str(flat), code],
    ).fetchdf()
    db.close()
    r = pd.read_parquet(
        ref,
        columns=[
            "gml_id",
            "ref_h_m",
            "height_type",
            "ref_floor_m",
            "ref_roof_m",
            "has_lod2",
            "ref_storeys",
        ],
    )
    c = r.merge(f, how="outer", on="gml_id", indicator=True, validate="one_to_one")
    k = c[c._merge == "both"].copy()
    k["dz"] = k.cal_height_m - k.ref_h_m
    k["min_dz"] = k.cal_zmin_m - k.ref_floor_m
    k["max_dz"] = k.cal_zmax_m - k.ref_roof_m
    k["measured_dz"] = k.measured_height - k.ref_h_m
    print(code, len(f), len(r), c._merge.value_counts().to_dict())
    print(k[["dz", "min_dz", "max_dz", "measured_dz"]].abs().describe().round(4))
    print(k.groupby("has_lod2").dz.agg(["size", lambda x: (x.abs() > 0.01).sum()]))
    return {
        "code": code,
        "pss_rows": len(f),
        "ref_rows": len(r),
        "common_ids": len(k),
        "pss_only": int((c._merge == "right_only").sum()),
        "ref_only": int((c._merge == "left_only").sum()),
        **{
            a: {
                "defined": int(k[a].count()),
                "diff_gt_1cm": int((k[a].abs() > 0.01).sum()),
                "diff_gt_1m": int((k[a].abs() > 1).sum()),
                "mae_m": float(k[a].abs().mean()),
                "max_abs_m": float(k[a].abs().max()),
            }
            for a in ["dz", "min_dz", "max_dz", "measured_dz"]
        },
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("flat", type=Path)
    p.add_argument("reference", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("jis")
    a = p.parse_args()
    results = verify(a.flat, a.reference, a.jis)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(results, indent=2), encoding="utf-8")
