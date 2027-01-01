"""Write horizontal-roof prisms from the single-polygon Higashikagawa survey."""

import json
from pathlib import Path

import numpy as np
from shapely.geometry import LinearRing, Point, Polygon
from shapely.geometry.polygon import orient


def separate_holes(rings):
    """Separate point contacts that would create a four-wall vertical edge.

    Work on the millimetre grid of the solid only. Keep the exterior and hole
    count intact. Among valid one-step moves choose the smallest area change.
    Refuse contacts which cannot be resolved within this tolerance.
    """
    prior = [LinearRing(rings[0])]
    for i, hole in enumerate(rings[1:], 1):
        for j, (x, y) in enumerate(hole):
            if all(edge.disjoint(Point(x, y)) for edge in prior):
                continue
            choices = []
            area = Polygon(hole).area
            for pt in [(x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)]:
                proposed = hole.copy()
                proposed[j] = pt
                ring = LinearRing(proposed)
                if ring.is_ccw or any(edge.intersects(ring) for edge in prior):
                    continue
                holes = rings[1:i] + [proposed] + rings[i + 1 :]
                if Polygon(rings[0], holes).is_valid:
                    choices.append((abs(Polygon(proposed).area - area), pt))
            if not choices:
                raise ValueError("Cannot separate courtyard contact within 1 mm")
            hole[j] = min(choices)[1]
        prior.append(LinearRing(hole))


def rings_mm(poly):
    """Counterclockwise outer ring, clockwise holes, no repeated end vertices."""
    if not isinstance(poly, Polygon) or poly.is_empty or not poly.is_valid:
        raise ValueError("A valid nonempty Polygon is required")
    poly = orient(poly, sign=1)
    rings = []
    for ring in (poly.exterior, *poly.interiors):
        pts = [(round(x * 1000), round(y * 1000)) for x, y in ring.coords[:-1]]
        if len(set(pts)) != len(pts):
            raise ValueError("Repeated vertex after millimetre rounding")
        rings.append(pts)
    if len(rings) > 1:
        separate_holes(rings)
    rounded = Polygon(rings[0], rings[1:])
    if not rounded.is_valid or not rounded.boundary.is_simple:
        raise ValueError("Invalid polygon after millimetre rounding")
    return rings


def prism(poly, base_m, height_m, vertices):
    """Return one outward-wound CityJSON shell including courtyard walls."""
    if not np.isfinite([base_m, height_m]).all() or round(height_m * 1000) <= 0:
        raise ValueError("Expected a finite base and positive height")
    base = round(base_m * 1000)
    roof = base + round(height_m * 1000)
    bottom, top, sides = [], [], []
    for ring in rings_mm(poly):
        lo = [vertices.setdefault((x, y, base), len(vertices)) for x, y in ring]
        hi = [vertices.setdefault((x, y, roof), len(vertices)) for x, y in ring]
        bottom.append(lo[::-1])
        top.append(hi)
        for i in range(len(ring)):
            sides.append([[lo[i - 1], lo[i], hi[i], hi[i - 1]]])
    return {
        "type": "Solid",
        "lod": "1",
        "boundaries": [[bottom, top, *sides]],
        "semantics": {
            "surfaces": [
                {"type": "GroundSurface"},
                {"type": "RoofSurface"},
                {"type": "WallSurface"},
            ],
            "values": [[0, 1] + [2] * len(sides)],
        },
    }


def write_cityjson(frame, destination):
    if frame.crs.to_epsg() != 6672 or not frame.building_id.is_unique:
        raise ValueError("Expected EPSG:6672 and unique building IDs")
    vertices, objects = {}, {}
    for row in frame[frame.roof_m.notna()].itertuples():
        objects[row.building_id] = {
            "type": "Building",
            "attributes": {
                "source_id": row.source_id,
                "survey_year": int(row.survey_year),
                "district": row.district,
                "usage_local": row.usage_local,
                "storeysAboveGround": int(row.storeys),
                "est_h_m": row.est_h_m,
                "base_m": round(row.base_m, 3),
                "roof_m": round(row.roof_m, 3),
                "ground_range_m": round(row.ground_range_m, 3),
                "height_method": row.method,
                "ground_source": row.ground_source,
                "solid_ring_adjusted": row.solid_ring_adjusted,
                "review": row.review,
            },
            "geometry": [prism(row.geometry, row.base_m, row.est_h_m, vertices)],
        }
    if not objects:
        raise ValueError("No extrudable buildings")
    coords = np.asarray(list(vertices), dtype=np.int64)
    bounds = np.concatenate([coords.min(axis=0), coords.max(axis=0)]) / 1000
    city = {
        "type": "CityJSON",
        "version": "2.0",
        "transform": {"scale": [0.001] * 3, "translate": [0.0] * 3},
        "metadata": {
            "title": "東かがわ市 建物高さ試作（香川県 都市計画基礎調査・Mapterhorn を加工）",
            "referenceSystem": "https://www.opengis.net/def/crs/EPSG/0/6672",
            "geographicalExtent": bounds.tolist(),
        },
        "CityObjects": objects,
        "vertices": list(vertices),
    }
    with Path(destination).open("w", encoding="utf-8") as stream:
        json.dump(
            city, stream, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        )
    return len(objects)
