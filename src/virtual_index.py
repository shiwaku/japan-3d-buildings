"""List VIRTUAL SHIZUOKA 2021 laser products without downloading the point archive."""

import csv
import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from time import sleep
from urllib.parse import quote
from urllib.request import urlopen
from xml.etree import ElementTree as ET

from paired_inputs import S3
from source_index import ROOT

LAYERS = ("Original", "Grid", "Ground")
INVENTORY = ROOT / "docs/virtual-layers.csv"
PAGE_LIMIT = 512 * 1024
MAX_PAGES = 50
TAG = re.compile(r"08[A-T][A-H][0-9]{4}")
HEADER = (
    "layer",
    "pages",
    "objects",
    "bytes",
    "standard_sheets",
    "variants",
    "canonical_sha256",
    "first_page",
)


def sheet(gx, gy):
    """Level 500 sheet from floor(easting/400), floor(northing/300), zone VIII."""
    row, col = -1 - gy, gx
    outer_row, r = divmod(int(row), 100)
    outer_col, c = divmod(int(col), 100)
    if not (-10 <= outer_row < 10 and -4 <= outer_col < 4):
        raise ValueError("Outside the supported grid")
    return f"08{chr(75 + outer_row)}{chr(69 + outer_col)}{r // 10}{c // 10}{r % 10}{c % 10}"


def bounds(tag):
    if not TAG.fullmatch(tag):
        raise ValueError(f"Expected a level 500 sheet in zone VIII: {tag}")
    r, c, rr, cc = map(int, tag[4:])
    left = ((ord(tag[3]) - 69) * 100 + 10 * c + cc) * 400
    top = -((ord(tag[2]) - 75) * 100 + 10 * r + rr) * 300
    return left, top - 300, left + 400, top


def asset(tag, layer):
    if layer not in LAYERS or not TAG.fullmatch(tag):
        raise ValueError("Unknown layer or sheet")
    return f"{S3}2021/LP/{layer}/08/{tag[2:4]}/{tag[4:6]}/{tag}.zip"


def index_url(layer, start=""):
    if layer not in LAYERS:
        raise ValueError("Unexpected layer")
    url = f"{S3}?list-type=2&prefix=2021/LP/{layer}/"
    return url + ("&start-after=" + quote(start, safe="") if start else "")


def parse_page(raw, layer, start):
    if len(raw) > PAGE_LIMIT or b"<!DOCTYPE" in raw or b"\x00" in raw:
        raise ValueError("Unexpected XML page")
    root = ET.fromstring(raw.decode("utf-8"))
    prefix = f"2021/LP/{layer}/"
    entries = root.findall("{*}Contents")
    more = root.findtext("{*}IsTruncated")
    if (
        root.findtext("{*}Name") != "virtual-shizuoka"
        or root.findtext("{*}Prefix") != prefix
        or root.findtext("{*}StartAfter", "") != start
        or root.findtext("{*}KeyCount") != str(len(entries))
        or more not in ("true", "false")
        or not 0 < len(entries) <= 1000
        or (more == "true" and len(entries) != 1000)
    ):
        raise ValueError("Unexpected bucket, prefix or pagination")
    rows = []
    for entry in entries:
        key = entry.findtext("{*}Key", "")
        size = int(entry.findtext("{*}Size", "0"))
        etag = entry.findtext("{*}ETag", "")
        if (
            not key.startswith(prefix)
            or key <= start
            or size <= 0
            or not re.fullmatch(r'"[a-f0-9]{32}(?:-[0-9]+)?"', etag)
        ):
            raise ValueError(f"Unexpected object after {start}: {key}")
        start = key
        rows.append((key, size, etag))
    return rows, more == "true"


@dataclass
class Inventory:
    sizes: dict
    summary: tuple


def listing(folder, layer, fetch=False):
    digest = hashlib.sha256()
    sizes = {}
    start = ""
    total = count = 0
    for page in range(1, MAX_PAGES + 1):
        path = Path(folder, f"s3-2021-{layer}-{page}.xml")
        download = fetch and not path.exists()
        if download:
            sleep(0.65)
            with urlopen(index_url(layer, start), timeout=60) as response:
                raw = response.read(PAGE_LIMIT + 1)
        else:
            with path.open("rb") as f:
                raw = f.read(PAGE_LIMIT + 1)
        rows, more = parse_page(raw, layer, start)
        if download:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as f:
                f.write(raw)
        for key, size, etag in rows:
            # Exclude opaque continuation tokens, not changes to object versions.
            digest.update(f"{key}\t{size}\t{etag}\n".encode())
            count += 1
            total += size
            start = key
            name = key.split("/")[-1]
            tag = name[:8].upper()
            canonical = asset(tag, layer)
            if S3 + key == canonical:
                if tag in sizes:
                    raise ValueError(f"Repeated sheet {tag}")
                sizes[tag] = size
            elif (S3 + key).lower() not in (
                canonical.lower(),
                canonical.lower().replace(".zip", "_2.zip"),
            ):
                raise ValueError(f"Unexpected product path {key}")
        if not more:
            break
    else:
        raise ValueError("Too many listing pages")
    return Inventory(
        sizes,
        (
            layer,
            page,
            count,
            total,
            len(sizes),
            count - len(sizes),
            digest.hexdigest(),
            index_url(layer),
        ),
    )


def write_csv(path, header, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)


def inventories(folder, fetch=False, index=INVENTORY):
    products = [listing(folder, layer, fetch) for layer in LAYERS]
    summaries = [p.summary for p in products]
    with index.open(encoding="utf-8-sig", newline="") as f:
        expected = list(csv.reader(f))
    if expected != [list(HEADER), *[list(map(str, r)) for r in summaries]]:
        raise ValueError("VIRTUAL SHIZUOKA object listing changed")
    raw, grid, ground = (p.sizes for p in products)
    if not raw.keys() <= grid.keys() & ground.keys():
        raise ValueError("A sheet is missing from the ground or grid layer")
    return {t: size + grid[t] for t, size in raw.items()}, summaries
