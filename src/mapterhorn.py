"""Interpolate a local Mapterhorn Terrain archive at survey footprint boundaries."""

import hashlib
import io
from functools import lru_cache
from pathlib import Path

import numpy as np
import shapely as sh
from PIL import Image
from pmtiles.reader import Reader
from pmtiles.tile import TileType
from pyproj import Transformer

TILE = 512
ZOOM = 16
HALF_WORLD = np.pi * 6378137.0


def decode_terrarium(payload):
    """Decode 512 px lossless Terrarium RGB. Transparent cells are unavailable."""
    with Image.open(io.BytesIO(payload)) as image:
        if image.size != (TILE, TILE) or image.mode not in ("RGB", "RGBA"):
            raise ValueError(f"Unexpected terrain tile {image.size} {image.mode}")
        rgb = np.asarray(image, dtype=np.float32)
    z = rgb[:, :, 0] * 256 + rgb[:, :, 1] + rgb[:, :, 2] / 256 - 32768
    if rgb.shape[2] == 4:
        z[rgb[:, :, 3] != 255] = np.nan
    return z


class Terrain:
    """Read only needed tiles from a PMTiles archive and record the inputs used."""

    def __init__(self, stream):
        def read(offset, length):
            stream.seek(offset)
            return stream.read(length)

        self.reader = Reader(lru_cache(maxsize=16)(read))
        header = self.reader.header()
        if header["tile_type"] != TileType.WEBP or not (
            header["min_zoom"] <= ZOOM <= header["max_zoom"]
        ):
            raise ValueError(f"Expected Mapterhorn Terrain WebP tiles at z{ZOOM}")
        self.manifest = {}
        self.tile = lru_cache(maxsize=48)(self._tile)

    def _tile(self, x, y):
        payload = self.reader.get(ZOOM, int(x), int(y))
        key = f"{ZOOM}/{x}/{y}"
        if payload is None:
            # Do not silently turn an incomplete download into sea-level terrain.
            raise ValueError(f"Missing Mapterhorn Terrain tile {key}")
        self.manifest[key] = hashlib.sha256(payload).hexdigest()
        return decode_terrarium(payload)


def interpolate(px, py, tile):
    """Bilinear sampling in global pixels, with integer coordinates at pixel centres."""
    ix, iy = np.floor(px).astype(np.int64), np.floor(py).astype(np.int64)
    tx, ty = ix // TILE, iy // TILE
    keys = tx * (1 << ZOOM) + ty
    order = np.argsort(keys)
    _, starts, counts = np.unique(keys[order], return_index=True, return_counts=True)
    values = np.empty(len(px))
    for start, count in zip(starts, counts):
        k = order[start : start + count]
        x, y = tx[k[0]], ty[k[0]]
        col, row = ix[k] % TILE, iy[k] % TILE
        dx, dy = px[k] - ix[k], py[k] - iy[k]
        # Load neighbours only where their pixels have nonzero weight.
        east = (col == TILE - 1) & (dx > 0)
        south = (row == TILE - 1) & (dy > 0)
        grid = np.empty((TILE + 1, TILE + 1), np.float32)
        grid[:TILE, :TILE] = tile(x, y)
        if east.any():
            grid[:TILE, TILE] = tile(x + 1, y)[:, 0]
        if south.any():
            grid[TILE, :TILE] = tile(x, y + 1)[0, :]
        if (east & south).any():
            grid[TILE, TILE] = tile(x + 1, y + 1)[0, 0]
        right, bottom = col + (dx > 0), row + (dy > 0)
        upper = grid[row, col] * (1 - dx) + grid[row, right] * dx
        lower = grid[bottom, col] * (1 - dx) + grid[bottom, right] * dx
        values[k] = upper * (1 - dy) + lower * dy
    return values


def pixels(xy, crs):
    tr = Transformer.from_crs(crs, 3857, always_xy=True)
    x, y = tr.transform(xy[:, 0], xy[:, 1])
    scale = (1 << ZOOM) * TILE / (2 * HALF_WORLD)
    return (HALF_WORLD + x) * scale - 0.5, (HALF_WORLD - y) * scale - 0.5


def aggregate(z, ids, n):
    """Give a base elevation only when the entire sampled boundary is covered."""
    low = np.full(n, np.inf)
    high = np.full(n, -np.inf)
    valid = np.isfinite(z)
    np.minimum.at(low, ids[valid], z[valid])
    np.maximum.at(high, ids[valid], z[valid])
    coverage = np.bincount(ids[valid], minlength=n) / np.maximum(
        np.bincount(ids, minlength=n), 1
    )
    low[coverage != 1] = np.nan
    high[coverage != 1] = np.nan
    return low, high - low, coverage


def estimate(geometry, archive):
    if geometry.crs.to_epsg() != 6672:
        raise ValueError("Expected Japan Plane Rectangular CS IV (EPSG:6672)")
    xy, ids = sh.get_coordinates(
        sh.segmentize(sh.boundary(geometry), max_segment_length=1.0), return_index=True
    )
    with Path(archive).open("rb") as stream:
        terrain = Terrain(stream)
        z = interpolate(*pixels(xy, geometry.crs), terrain.tile)
    return (*aggregate(z, ids, len(geometry)), terrain.manifest)
