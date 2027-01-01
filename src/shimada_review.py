"""Rebuild review and boundary-sensitivity tables from the two local samples."""

import argparse
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pyarrow as pa

from fetch_shimada_lidar import EXTRA, TILES
from shimada_lidar import compare, summarize
from shimada_report import by_area, detail, save


def classify_missing(g):
    missing = g[g.storeys.isna()].copy()
    # Preserve overlapping reasons in flags, but partition the cases for counting.
    missing["decision"] = np.select(
        [missing.lp_h_m.isna(), missing.lp_h_m < 2, missing.iqr_m > 5, missing.review],
        ["withhold", "low", "wide", "other_review"],
        default="candidate",
    )
    if not missing.decision.eq("candidate").equals(missing.use_lp):
        raise ValueError("Review flags disagree with the original height checks")
    return missing


def review_table(data, cohort):
    missing = classify_missing(data)
    rows = []
    for reason, part in missing.groupby("decision", sort=True):
        rows.append(
            {
                "cohort": cohort,
                "reason": reason,
                "n": len(part),
                "under30": int((part.area_m2 < 30).sum()),
                "under1m": int((part.lp_h_m < 1).sum()),
                "ground_majority": int((part.ground_fraction >= 0.5).sum()),
                "min_height_m": part.lp_h_m.min(),
                "median_height_m": part.lp_h_m.median()
                if part.lp_h_m.notna().any()
                else np.nan,
                "max_height_m": part.lp_h_m.max(),
                "checked": part.lp_error.count(),
                "mae_m": part.lp_error.abs().mean(),
            }
        )
    return pd.DataFrame(rows)


def boundary_table(g):
    """Paired comparisons only. The ground is shared by the two roof estimates."""
    valid = g.change_m.notna()
    shifted = g.change_m.abs() > 1 + 1e-8
    groups = {
        "comparable": valid,
        "shift_over_1m": valid & shifted,
        "shift_at_most_1m": valid & ~shifted,
        "no_inner_comparison": ~valid,
    }
    rows = []
    for label, mask in groups.items():
        part = g[mask]
        # The implicit raw-float height is for diagnostics only. Never replace lp_h_m.
        matched = part[part.lp_error.notna() & part.change_m.notna()]
        before = matched.lp_error.abs()
        after = (matched.lp_error + matched.change_m).abs()
        rows.append(
            {
                "group": label,
                "n": len(part),
                "review": int(part.review.sum()),
                "unflagged_missing": int((part.storeys.isna() & part.use_lp).sum()),
                "max_shift_m": part.change_m.abs().max(),
                "checked": len(matched),
                "mae_original_m": before.mean(),
                "mae_inset_m": after.mean(),
                "closer": int((after < before - 1e-8).sum()),
                "farther": int((after > before + 1e-8).sum()),
                "original_over_1m": int((before > 1 + 1e-8).sum()),
                "inset_over_1m": int((after > 1 + 1e-8).sum()),
            }
        )
    return pd.DataFrame(rows)


def run(pilot_path, extra_path, out):
    pa.set_cpu_count(1)
    pa.set_io_thread_count(1)
    pilot, extra = [
        detail(compare(gpd.read_parquet(path, use_threads=False)))
        for path in (pilot_path, extra_path)
    ]
    for data, tiles in [(pilot, TILES), (extra, EXTRA)]:
        if set(data.tile) != set(tiles) or data.crs.to_epsg() != 6676:
            raise ValueError("Unexpected sheets or projection")
    both = pd.concat([pilot, extra], ignore_index=True)
    if not both.source_id.is_unique or not both.loc[both.ref_ok, "gml_id"].is_unique:
        raise ValueError("Overlapping footprints or references between cohorts")
    out.mkdir(exist_ok=True, parents=True)
    coverage, metrics = summarize(extra)
    save(coverage, out / "shimada_extra_coverage.csv")
    save(metrics, out / "shimada_extra_metrics.csv")
    sizes = []
    checks = []
    for label, g in [("pilot", pilot), ("extra", extra)]:
        b = by_area(g)
        b.insert(0, "cohort", label)
        b["checked_pct"] = 100 * b.checked / b.missing
        sizes.append(b)
        checks.append(review_table(g, label))
    save(pd.concat(sizes), out / "shimada_review_sizes.csv")
    save(pd.concat(checks), out / "shimada_review_groups.csv")
    save(boundary_table(extra), out / "shimada_review_boundary.csv")
    # Keep building-level reasons local, including the cases with no reference.
    local = classify_missing(extra)
    local["shift_over_1m"] = (
        local.change_m.abs().gt(1 + 1e-8).where(local.change_m.notna())
    )
    cols = [
        "tile",
        "source_id",
        "area_m2",
        "lp_status",
        "flags",
        "decision",
        "lp_h_m",
        "inner_points",
        "change_m",
        "shift_over_1m",
        "lp_error",
    ]
    save(local[cols], extra_path.parent / "missing_review.csv")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--pilot", type=Path, default=Path("work/shimada_lp/shimada_lidar.parquet")
    )
    p.add_argument(
        "--extra", type=Path, default=Path("work/shimada_extra/extra.parquet")
    )
    p.add_argument("--out", type=Path, default=Path("work/shimada_extra"))
    args = p.parse_args()
    run(args.pilot, args.extra, args.out)
