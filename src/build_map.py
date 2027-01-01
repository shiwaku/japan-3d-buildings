"""Bundle the Higashikagawa Web map with local footprints and MapLibre GL JS."""

import argparse
import json
from pathlib import Path

import geopandas as gpd
import shapely as sh


def feature_collection(g):
    features = []
    for row in g.to_crs(4326).itertuples():
        props = {
            "district": row.district,
            "use": row.usage_local,
            "height": int(row.est_h_m) if row.status == "solid" else 0,
            "floors": int(row.storeys) if row.status == "solid" else 0,
            "base": round(row.base_m, 3),
            "range": round(row.ground_range_m, 3),
            "area": round(row.area_m2, 5),
            "review": row.review,
        }
        geom = json.loads(sh.to_geojson(row.geometry))
        geom["coordinates"] = [
            [[round(lon, 8), round(lat, 8)] for lon, lat in ring]
            for ring in geom["coordinates"]
        ]
        features.append(
            {
                "type": "Feature",
                "id": int(row.source_id),
                "properties": props,
                "geometry": geom,
            }
        )
    return {"type": "FeatureCollection", "features": features}


def build_map(folder, dist):
    g = gpd.read_parquet(folder / "higashikagawa.parquet")
    data = json.dumps(
        feature_collection(g),
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    )
    html = Path(__file__).with_name("map.html").read_text(encoding="utf-8")
    html = html.replace(
        "/*MAPLIBRE_CSS*/", (dist / "maplibre-gl.css").read_text(encoding="utf-8")
    )
    html = html.replace(
        "/*MAPLIBRE_JS*/", (dist / "maplibre-gl.js").read_text(encoding="utf-8")
    )
    html = html.replace(
        "<!--LICENSE-->", (dist / "LICENSE.txt").read_text(encoding="utf-8")
    )
    html = html.replace("/*BUILDINGS*/", data.replace("<", "\\u003c"))
    (folder / "index.html").write_text(html, encoding="utf-8")
    print("Map features", len(g), folder / "index.html")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dist", type=Path, help="maplibre-gl@5.24.0 dist directory")
    parser.add_argument("--out", type=Path, default=Path("work/higashikagawa"))
    args = parser.parse_args()
    build_map(args.out, args.dist)
