"""Build a self-contained, one-mesh-at-a-time viewer of the 2023 survey."""

import argparse
import json
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pyarrow as pa
import shapely as sh

from higashikagawa_sources import group_summaries, mesh_assignments, pending
from source_index import ROOT, inputs

HERE = Path(__file__).resolve().parent


def inline(value):
    # Keep JSON inert inside a script element, including in local file:// pages.
    return json.dumps(
        value, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).replace("<", r"\u003c")


def paths(polygons):
    """Millimetre-precision view coordinates, east and south, local to this group."""
    if not (polygons.geom_type == "Polygon").all():
        raise ValueError("Expected survey polygons")
    west, _, _, north = polygons.total_bounds
    local = sh.transform(
        polygons.values,
        lambda xy: np.round((xy - [west, north]) * [1, -1], 3),
    )
    if not sh.is_valid(local).all() or (sh.area(local) <= 0).any():
        raise ValueError("Rounding would damage a footprint")

    def ring(r):
        return "M" + " ".join(f"{x},{y}" for x, y in r.coords[:-1]) + "Z"

    return [
        ring(p.exterior) + "".join(ring(hole) for hole in p.interiors) for p in local
    ]


def attach_surveys(g, candidates, sources):
    """Keep source links restricted to footprints actually intersected in the audit."""
    if not g.src_fid.is_unique or not g.source_id.is_unique:
        raise ValueError("Duplicate source keys")
    g = g.copy()
    g["mesh"], g["cross"] = mesh_assignments(
        g.geometry.to_crs(6668), g.representative_point().to_crs(6668)
    )
    flags = sources[["only_R01H0059", "only_R02H0039", "both_surveys"]]
    if (
        not flags.isin([0, 1]).all().all()
        or not flags.sum(axis=1).eq(1).all()
        or not candidates.src_fid.is_unique
        or len(candidates) != len(flags)
    ):
        raise ValueError("Ambiguous survey link")
    ids = candidates.src_fid.to_list()
    by_id = g.set_index("src_fid")
    waiting = g.status.eq("height_missing") & g.area_m2.ge(1)
    if set(g.loc[waiting, "src_fid"]) != set(ids) or not np.array_equal(
        by_id.loc[ids, "mesh"].to_numpy(), sources.mesh3.to_numpy()
    ):
        raise ValueError("Survey and viewer assignments disagree")
    lookup = dict(zip(ids, flags.to_numpy() @ [1, 2, 3], strict=True))
    g["origin"] = g.src_fid.map(lookup).fillna(0).astype(int)
    return g


def package(g, grid):
    if (
        not g.source_id.astype(str).str.fullmatch(r"[1-9][0-9]{0,7}").all()
        or not g.source_id.is_unique
        or not g.mesh.str.fullmatch(r"[0-9]{8}").all()
    ):
        raise ValueError("Unexpected source ID or mesh number")
    g = g.copy()
    meta = {}
    for field in ("district", "usage_local", "structure_local"):
        if g[field].isna().any():
            raise ValueError(f"Missing {field}")
        meta[field] = sorted(g[field].unique().tolist())
        g[field + "_ix"] = pd.Categorical(g[field], categories=meta[field]).codes
    rank = dict(zip(grid.mesh3, grid["rank"], strict=True))
    meta["cells"] = []
    blocks = []
    groups = g.groupby("mesh", sort=False)
    for code in sorted(groups.groups, key=lambda c: (rank.get(c, len(rank) + 1), c)):
        cell = groups.get_group(code).copy()
        cell["view_id"] = cell.source_id.astype(int)
        cell = cell.sort_values("view_id")
        waiting = cell.origin.gt(0)
        missing = cell.est_h_m.isna()
        review = cell.review.ne("")
        if (
            not waiting.equals(missing & ~review)
            or not missing.equals(cell.status.eq("height_missing"))
            or not cell.status.isin(["solid", "height_missing"]).all()
            or not cell.loc[~missing, "storeys"].mod(1).eq(0).all()
            or not missing.equals(cell.storeys.isna())
            or not missing.equals(cell.roof_m.isna())
            or not cell.review.isin(["", "small_area", "terrain"]).all()
            or not cell.loc[~missing, "est_h_m"].gt(0).all()
        ):
            raise ValueError("Review height and warning states")
        # Ordered district names also support navigation to less frequent districts.
        members = cell.district_ix.value_counts().index.to_list()
        meta["cells"].append(
            {
                "code": code,
                "rank": int(rank.get(code, 0)),
                "districts": members,
                "total": len(cell),
                "pending": int(waiting.sum()),
                "tiny": int((missing & review).sum()),
                "held": int((~missing & review).sum()),
            }
        )
        rows = []
        for r, path in zip(cell.itertuples(), paths(cell.geometry), strict=True):
            solid = r.status == "solid"
            rows.append(
                inline(
                    [
                        r.view_id,
                        r.district_ix,
                        r.usage_local_ix,
                        r.structure_local_ix,
                        float(r.est_h_m) if solid else None,
                        int(r.storeys) if solid else None,
                        round(r.base_m, 3),
                        round(r.ground_range_m, 3),
                        round(r.area_m2, 6),
                        r.review,
                        r.origin,
                        int(r.cross),
                        path,
                    ]
                )
            )
        # Each line begins with the source ID. An ID lookup needs no geometry JSON
        # parsing outside the destination mesh.
        content = "[\n" + ",\n".join(rows) + "\n]"
        blocks.append(
            f'<script id="m{code}" type="application/json">{content}</script>'
        )
    return meta, blocks


def build(source, cache, fetch=False):
    pa.set_cpu_count(1)
    pa.set_io_thread_count(1)
    candidates, sources, reviewed = pending(
        source, inputs(cache, {"higashikagawa"}, fetch)
    )
    _, grid = group_summaries(sources, reviewed)
    baseline = pd.read_csv(
        ROOT / "results/mesh_37207_sources.csv", dtype={"mesh3": str}
    )
    pd.testing.assert_frame_equal(grid, baseline, check_dtype=False)
    g = gpd.read_parquet(source, use_threads=False)
    g = attach_surveys(g, candidates, sources)
    meta, blocks = package(g, grid)
    html = (HERE / "higashikagawa_light.html").read_text(encoding="utf-8")
    for key, script in (
        ("RENDERER", "shimada_3d.js"),
        ("VIEWER", "higashikagawa_light.js"),
    ):
        html = html.replace(f"/*{key}*/", (HERE / script).read_text(encoding="utf-8"))
    html = html.replace("<!--META-->", inline(meta)).replace(
        "<!--CELLS-->", "\n".join(blocks)
    )
    output = source.with_name("light.html")
    output.write_text(html, encoding="utf-8", newline="\n")
    print(output, output.stat().st_size, "bytes")
    print(
        len(g),
        "footprints,",
        len(blocks),
        "meshes, max",
        max(c["total"] for c in meta["cells"]),
    )
    print(meta["cells"][0])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source", type=Path, default=Path("work/higashikagawa/higashikagawa.parquet")
    )
    parser.add_argument("--cache", type=Path, default=Path("work/sources"))
    parser.add_argument(
        "--fetch", action="store_true", help="Fetch missing public survey indexes only"
    )
    args = parser.parse_args()
    build(args.source, args.cache, args.fetch)
