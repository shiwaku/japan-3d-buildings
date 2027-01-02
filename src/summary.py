"""Rebuild the small, shareable pilot tables from local building-level data."""

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

AREAS = {
    "37201": ("高松市", 2022, "survey_height", "full_37201"),
    "22209": ("島田市", 2023, "survey_floors", "grid_22209"),
    "13104": ("新宿区", 2025, "lidar", "las_13104"),
    "13101": ("千代田区", 2025, "lidar", "las_13101"),
}


def metrics(delta):
    values = np.asarray(delta, dtype=float)
    if not values.size or not np.isfinite(values).all():
        raise ValueError("Expected a non-empty set of finite height differences")
    distances = np.abs(values)
    return {
        "n": len(values),
        "bias_m": values.mean(),
        "mae_m": distances.mean(),
        "median_abs_m": np.median(distances),
        "p90_abs_m": np.quantile(distances, 0.90),
        "rmse_m": np.sqrt(np.mean(values**2)),
        "within_3_pct": np.mean(distances <= 3 + 1e-8) * 100,
    }


def compare_floors(train, test, *, city_code="22209"):
    groups = train.groupby("storeys").ref_h_m.agg(["size", "median"])
    lookup = groups.loc[groups["size"] >= 100, "median"]
    prediction = test.storeys.map(lookup).astype(float)
    fallback = test.rule_h_m
    estimates = {
        "three_m_per_floor": 3.0 * test.storeys,
        "kagawa_rule": fallback,
        "takamatsu_median": prediction.fillna(fallback),
    }
    return [
        {
            "city_code": city_code,
            "method": key,
            "fallback_n": int(prediction.isna().sum())
            if key == "takamatsu_median"
            else 0,
            **metrics(height - test.ref_h_m),
        }
        for key, height in estimates.items()
    ]


def run(work, out):
    totals, surveys = [], {}
    for code, (name, fy, method, stem) in AREAS.items():
        fields = ["use_main", "gml_id", "est_h_m", "ref_h_m", "err_m"]
        if method.startswith("survey"):
            fields += ["storeys", "rule_h_m"]
        raw = pd.read_parquet(work / (stem + ".parquet"), columns=fields)
        matched = raw.loc[raw.use_main]
        if matched.gml_id.isna().any() or not matched.gml_id.is_unique:
            raise ValueError(f"{code}: missing or duplicate building IDs")
        delta = matched.est_h_m - matched.ref_h_m
        np.testing.assert_allclose(delta, matched.err_m, atol=1e-7, rtol=0)
        totals.append(
            {
                "city_code": code,
                "name": name,
                "ref_fy": fy,
                "method": method,
                "inputs": len(raw),
                "height_available": int(raw.est_h_m.notna().sum()),
                **metrics(delta),
            }
        )
        if method.startswith("survey"):
            surveys[code] = matched

    transfer = compare_floors(surveys["37201"], surveys["22209"])
    out.mkdir(parents=True, exist_ok=True)
    for title, rows in [("summary", totals), ("shimada_transfer_metrics", transfer)]:
        pd.DataFrame(rows).round(6).to_csv(
            out / (title + ".csv"),
            encoding="utf-8-sig",
            index=False,
            lineterminator="\n",
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, default=Path("work"))
    parser.add_argument("--out", type=Path, default=Path("results"))
    args = parser.parse_args()
    run(args.work, args.out)
