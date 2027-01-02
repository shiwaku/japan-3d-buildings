"""Build an offline comparison map with local row numbers and no raw point data."""

import json
from pathlib import Path

import shapely as sh

from shimada_report import path_data
from virtual_index import bounds

HERE = Path(__file__).parent
FLAGS = ("low", "wide", "sparse", "ground", "slope", "boundary", "untested")


def page(outer, data, tile, city):
    left, _, _, top = bounds(tile)
    if len(outer) != len(data) or data.empty:
        raise ValueError("Expected a footprint for every map row")
    table = data[
        [
            "area_m2",
            "kind",
            "lp_h_m",
            "reference_m",
            "base_m",
            "lp_roof_m",
            "point_count",
            "shift_m",
            "lp_status",
            *FLAGS,
        ]
    ].copy()
    table["path"] = [path_data(g, left, top) for g in outer]
    table["delta_m"] = data.lp_h_m - data.reference_m
    if table.path.duplicated().any() or not (sh.area(outer) > 0).all():
        raise ValueError("Unexpected or duplicate drawing paths")
    # Stable local IDs. Do not add source feature IDs or addresses to the HTML.
    table = table.sort_values("path").reset_index(drop=True)
    table["flags"] = [
        ",".join(k for k in FLAGS if row[k]) for row in table.to_dict(orient="records")
    ]
    table = table.drop(columns=list(FLAGS)).rename(columns={"area_m2": "area"})
    table["source_id"] = [str(i + 1).zfill(3) for i in range(len(table))]
    return {
        "tile": tile,
        "city": city,
        "rows": json.loads(table.to_json(orient="records", double_precision=5)),
    }


def make_map(pages, path):
    payload = json.dumps(
        pages, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).replace("<", "\\u003c")
    html = (HERE / "virtual_map.html").read_text(encoding="utf-8")
    html = html.replace(
        "/*RENDERER*/", (HERE / "shimada_3d.js").read_text(encoding="utf-8")
    )
    html = html.replace(
        "/*CONTROLS*/", (HERE / "virtual_map.js").read_text(encoding="utf-8")
    )
    html = html.replace("/*DATA*/", payload)
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(html, encoding="utf-8", newline="\n")
