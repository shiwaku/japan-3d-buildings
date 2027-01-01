"""Small offline examples for the terrain sampler, CityJSON and web map."""

import io
import json
import sys
import unittest
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

import geopandas as gpd
import numpy as np
from PIL import Image
from shapely.geometry import Polygon, box

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from build_map import feature_collection
from higashikagawa import classify
from mapterhorn import aggregate, decode_terrarium, interpolate, pixels
from solids import prism, write_cityjson


class TerrainTests(unittest.TestCase):
    def test_negative_zero_and_unknown(self):
        im = Image.new("RGBA", (512, 512), (128, 0, 0, 255))
        im.putpixel((1, 0), (127, 255, 128, 255))
        im.putpixel((2, 0), (128, 10, 64, 255))
        im.putpixel((3, 0), (0, 0, 0, 0))
        buf = io.BytesIO()
        im.save(buf, "WEBP", lossless=True)
        heights = decode_terrarium(buf.getvalue())
        np.testing.assert_allclose(heights[0, :4], [0, -0.5, 10.25, np.nan])

    def test_global_pixel_centres_and_y_axis(self):
        x, y = pixels(np.array([[0, 0], [90, 45]]), 4326)
        np.testing.assert_allclose(x, [2**24 - 0.5, 3 * 2**23 - 0.5])
        self.assertAlmostEqual(y[0], 2**24 - 0.5, places=7)
        self.assertLess(y[1], y[0])

    def test_four_tile_corner_and_unsorted_points(self):
        def tile(x, y):
            return np.full((512, 512), x + y * 10, dtype=np.float32)

        z = interpolate(
            np.array([512, 511.25, 511.75, 0.0]),
            np.array([512, 511.50, 511.00, 511.75]),
            tile,
        )
        np.testing.assert_allclose(z, [11, 5.25, 0.75, 7.5])

    def test_integer_boundary_no_neighbour(self):
        def tile(x, y):
            self.assertEqual((x, y), (0, 0))
            pixels = np.full((512, 512), np.nan, dtype=np.float32)
            pixels[-1, -1] = -3.25
            return pixels

        z = interpolate(np.array([511.0]), np.array([511.0]), tile)
        self.assertEqual(z[0], -3.25)

    def test_partial_coverage_withholds_base(self):
        low, spread, coverage = aggregate(
            np.array([1.5, -0.5, 4, np.nan]), np.array([0, 0, 1, 1]), 3
        )
        np.testing.assert_allclose(low, [-0.5, np.nan, np.nan])
        np.testing.assert_allclose(spread, [2, np.nan, np.nan])
        np.testing.assert_allclose(coverage, [1, 0.5, 0])


class ModelTests(unittest.TestCase):
    def test_closed_oriented_shell_with_courtyard(self):
        p = Polygon(box(0, 0, 8, 10).exterior, [box(2, 2, 5, 7).exterior])
        vertices = {}
        shape = prism(p, -0.5, 8, vertices)
        faces = shape["boundaries"][0]
        self.assertEqual(len(faces), 10)
        self.assertEqual(len(faces[0]), 2)
        self.assertEqual(len(vertices), 16)
        edges = Counter(
            (a, b)
            for face in faces
            for ring in face
            for a, b in zip(ring, ring[1:] + ring[:1])
        )
        for (a, b), count in edges.items():
            self.assertEqual((count, edges[b, a]), (1, 1))
        points = list(vertices)
        self.assertEqual({z for x, y, z in points}, {-500, 7500})
        for index, expected in [(0, False), (1, True)]:
            outer, hole = faces[index]
            self.assertEqual(
                Polygon([points[i] for i in outer]).exterior.is_ccw, expected
            )
            self.assertNotEqual(
                Polygon([points[i] for i in hole]).exterior.is_ccw, expected
            )

    def test_touching_courtyard_separated_only_for_solid(self):
        p = Polygon(
            [(0, 0), (5, 0), (10, 0), (10, 10), (0, 10)], [[(5, 0), (7, 1), (4, 2)]]
        )
        v = {}
        prism(p, 0.0, 5, v)
        self.assertFalse(p.boundary.is_simple)
        self.assertEqual(len(v), 16)
        self.assertIn((5000, 0, 0), v)
        self.assertIn((5000, 1, 0), v)

    def test_contact_requiring_more_than_one_mm_rejected(self):
        p = Polygon([(0, 0), (10, 0), (10, 10), (0, 10)], [[(0, 0), (2, 1), (1, 2)]])
        with self.assertRaisesRegex(ValueError, "within 1 mm"):
            prism(p, 0, 5, {})

    def test_invalid_prism_rejected(self):
        for h in [0.0, -1.0, np.nan]:
            with self.assertRaises(ValueError):
                prism(box(0, 0, 10, 10), 1, h, {})

    def test_map_keeps_missing_heights_cityjson_omits_them(self):
        g = gpd.GeoDataFrame(
            {
                "building_id": ["A", "B"],
                "source_id": ["10", "11"],
                "district": "湊",
                "usage_local": "住宅",
                "survey_year": 2023,
                "storeys": [2, 0],
                "base_m": [-0.5, 3.2],
                "est_h_m": [8, np.nan],
                "ground_range_m": [8.1, 0.3],
                "ground_source": "test",
                "method": "test",
                "area_m2": [64.0, 0.8],
            },
            geometry=[
                box(77000, 138000, 77008, 138008),
                box(77009, 138000, 77010, 138000.8),
            ],
            crs=6672,
        )
        classify(g)
        self.assertEqual(g.review.tolist(), ["terrain", "small_area"])
        self.assertEqual(g.status.tolist(), ["solid", "height_missing"])
        self.assertTrue(np.isnan(g.roof_m.iloc[1]))
        with TemporaryDirectory() as tmp:
            dest = Path(tmp) / "check.city.json"
            self.assertEqual(write_cityjson(g, dest), 1)
            obj = json.loads(dest.read_text(encoding="utf-8"))["CityObjects"]
            self.assertEqual(list(obj), ["A"])
            self.assertEqual(obj["A"]["attributes"]["roof_m"], 7.5)
        features = feature_collection(g)["features"]
        self.assertEqual([f["properties"]["height"] for f in features], [8, 0])
        lon, lat = features[0]["geometry"]["coordinates"][0][0]
        self.assertTrue(134 < lon < 135 and 34 < lat < 35)
