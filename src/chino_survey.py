"""Stream the 2021 Chino land-use map and verify its KML display heights."""

import re
from zipfile import ZipFile

import geopandas as gpd
import numpy as np
from lxml import etree
from shapely.geometry import Polygon


def placemarks(stream):
    # The published KML uses xsi:schemaLocation without declaring the xsi prefix.
    # Bind that prefix once in memory. Do not recover other malformed XML.
    head = stream.read(8192)
    if b"xsi:schemaLocation" in head and b"xmlns:xsi=" not in head:
        head = head.replace(
            b"<kml ", b'<kml xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" ', 1
        )
    parser = etree.XMLPullParser(
        events=("end",),
        tag="{*}Placemark",
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
    )
    parser.feed(head)
    while chunk := stream.read(65536):
        parser.feed(chunk)
        for _, element in parser.read_events():
            yield element
            element.clear()
            while element.getprevious() is not None:
                del element.getparent()[0]
    parser.close()
    for _, element in parser.read_events():
        yield element


def record(mark):
    data = mark.findtext("{*}description") or ""
    items = re.findall(r"<td>\s*([^<]*)\s*</td>", data)
    if len(items) != 7 or items[1::2] != ["主用途", "地上階数", "地下階数"]:
        raise ValueError("Review building description fields")
    floors, basement = int(items[4]), int(items[6])
    (poly,) = mark.findall(".//{*}Polygon")
    if (
        poly.findtext("{*}altitudeMode") != "relativeToGround"
        or poly.findtext("{*}extrude") != "1"
        or not 0 <= floors <= 12
        or not 0 <= basement <= 3
    ):
        raise ValueError("Unexpected KML height convention")

    def ring(boundary):
        xyz = boundary.findtext("{*}LinearRing/{*}coordinates")
        values = np.asarray([vertex.split(",") for vertex in xyz.split()], dtype=float)
        if (
            values.ndim != 2
            or values.shape[1] != 3
            or len(values) < 4
            or not np.isfinite(values).all()
            or not np.array_equal(values[0], values[-1])
            or not (values[:, 2] == 3 * floors).all()
        ):
            raise ValueError("Check KML ring or display height")
        return values[:, :2]

    (outer,) = poly.findall("{*}outerBoundaryIs")
    shape = Polygon(
        ring(outer), [ring(inner) for inner in poly.findall("{*}innerBoundaryIs")]
    )
    return floors, basement, shape


def read_chino(path):
    stores = []
    basements = []
    shapes = []
    with ZipFile(path) as archive, archive.open("doc.kml") as f:
        for mark in placemarks(f):
            storeys, basement, shape = record(mark)
            stores.append(storeys)
            basements.append(basement)
            shapes.append(shape)
    if not shapes:
        raise ValueError("No Chino buildings")
    return gpd.GeoDataFrame(
        {"storeys": stores, "basement": basements}, geometry=shapes, crs=4326
    )
