"""PLATEAU CityGML reader. Uses the lod1Solid itself, never a building attribute, as the reference."""

import argparse
import json
import time
from collections import Counter
from contextlib import nullcontext
from pathlib import Path
from zipfile import ZipFile

import geopandas as gpd
import numpy as np
from lxml import etree as ET
from shapely.geometry import MultiPolygon, Polygon

GML = "{http://www.opengis.net/gml}"
BS = "{http://www.opengis.net/citygml/building/2.0}"
NS = "{*}"


def height_geometry(solid):
    """Z limits and vertical consistency of a horizontal prism."""
    if solid is None:
        return np.nan, np.nan, False
    coord = [p.text for p in solid.iter(GML + "posList") if p.text]
    if not coord:
        coord = [p.text for p in solid.iter(GML + "pos") if p.text]
    if not coord:
        return np.nan, np.nan, False
    values = np.fromstring(" ".join(coord), sep=" ")
    if len(values) % 3 != 0 or len(values) < 12:
        return np.nan, np.nan, False
    z = values[2::3]
    lo, hi = float(z.min()), float(z.max())
    ok = (
        hi > lo
        and lo > -1000
        and hi < 5000
        and not np.any((z > lo + 0.01) & (z < hi - 0.01))
    )
    return lo, hi, bool(ok)


def ring(node):
    segs = [p.text for p in node.iter(GML + "posList") if p.text]
    if not segs:
        segs = [p.text for p in node.iter(GML + "pos") if p.text]
    if not segs:
        return None
    a = np.fromstring(" ".join(segs), sep=" ")
    if len(a) < 9 or len(a) % 3:
        return None
    # EPSG:6697 in CityGML is latitude, longitude, orthometric height.
    return a.reshape(-1, 3)[:, 1::-1]


def footprint(b):
    for method in ("lod0RoofEdge", "lod0FootPrint"):
        lod0 = b.find(BS + method)
        if lod0 is None:
            continue
        polys = []
        for p in lod0.iter(GML + "Polygon"):
            shell = p.find(GML + "exterior")
            if shell is None:
                continue
            edge = ring(shell)
            holes = [ring(h) for h in p.findall(GML + "interior")]
            if edge is not None and all(h is not None for h in holes):
                polys.append(Polygon(edge, holes))
        if polys:
            return (polys[0] if len(polys) == 1 else MultiPolygon(polys)), method
    return None, "missing"


def read_value(b, name):
    return b.findtext(".//{*}" + name)


def number(v, lower, upper):
    try:
        x = float(v)
    except (ValueError, TypeError):
        return np.nan
    return x if lower <= x <= upper else np.nan


def buildings(stream, name):
    iterator = ET.iterparse(
        stream,
        events=("end",),
        tag=[BS + "Building", GML + "Envelope"],
        no_network=True,
        load_dtd=False,
        resolve_entities=False,
        huge_tree=False,
    )
    crs = None
    for _, b in iterator:
        if b.tag == GML + "Envelope":
            crs = b.get("srsName", "").split("/")[-1]
            continue
        if crs != "6697":
            raise ValueError(f"Unexpected CityGML CRS {crs} in {name}")
        lo, hi, solid_ok = height_geometry(b.find(BS + "lod1Solid"))
        g, style = footprint(b)
        city = read_value(b, "city") or ""
        # A Building may contain child parts. Use direct children for its own heights.
        q = b.find(".//{*}DataQualityAttribute")
        data = {
            "gml_id": b.get(GML + "id"),
            "admin_code": city,
            "mesh": Path(name).name.split("_")[0],
            "ref_floor_m": lo,
            "ref_roof_m": hi,
            "ref_h_m": (hi - lo if solid_ok else np.nan),
            "ref_valid": solid_ok,
            "ref_fp_type": style,
            "height_type": read_value(q, "lod1HeightType") if q is not None else None,
            "geom1_src": read_value(q, "geometrySrcDescLod1")
            if q is not None
            else None,
            "survey1_src": read_value(q, "publicSurveySrcDescLod1")
            if q is not None
            else None,
            "ref_storeys": number(b.findtext(BS + "storeysAboveGround"), 1, 250),
            "ref_measured": number(b.findtext(BS + "measuredHeight"), 0.01, 1000),
            "ref_usage": b.findtext(BS + "usage"),
            "has_lod2": b.find(BS + "lod2Solid") is not None,
            "geometry": g,
        }
        b.clear()
        parent = b.getparent()
        if parent is not None and parent.getparent() is not None:
            while parent.getprevious() is not None:
                del parent.getparent()[0]
        yield data


def extract(path, dest, code):
    path, dest = Path(path), Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    start = time.time()
    with nullcontext(None) if path.is_dir() else ZipFile(path) as z:
        allfiles = (
            [p.relative_to(path).as_posix() for p in path.rglob("*.gml")]
            if not z
            else z.namelist()
        )
        names = sorted(
            n
            for n in allfiles
            if "udx/bldg/" in n and n.endswith(".gml") and "_bldg_" in n
        )
        if not names:
            raise ValueError(f"No PLATEAU building files under {path.name}")
        for i, n in enumerate(names, 1):
            with z.open(n) if z else (path / n).open("rb") as src:
                rows.extend(buildings(src, n))
            if i % 25 == 0 or i == len(names):
                print(
                    f"{code} {i}/{len(names)} files, {len(rows):,} rows, {time.time() - start:.1f}s",
                    flush=True,
                )
    frame = gpd.GeoDataFrame(rows, crs=6668)
    summary = {
        "dataset": path.name,
        "code": code,
        "files": len(names),
        "rows": len(frame),
        "codes": dict(Counter(frame.admin_code)),
        "invalid_or_absent_lod1": int((~frame.ref_valid).sum()),
        "missing_footprints": int(frame.geometry.isna().sum()),
        "duplicate_ids": int(frame.gml_id.duplicated().sum()),
    }
    local = frame[frame.admin_code == code].copy()
    summary.update(
        kept=len(local), sources=dict(Counter(local.height_type.fillna("null")))
    )
    if len(local) == 0 or local.gml_id.isna().any() or local.gml_id.duplicated().any():
        raise ValueError(summary)
    if not (
        120 < local.total_bounds[0] < local.total_bounds[2] < 155
        and 18 < local.total_bounds[1] < local.total_bounds[3] < 48
    ):
        raise ValueError("Check axis order")
    print(summary, flush=True)
    local.to_parquet(dest, index=False, compression="zstd", schema_version="1.0.0")
    dest.with_suffix(".json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("src", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("jis")
    a = p.parse_args()
    extract(a.src, a.out, a.jis)
