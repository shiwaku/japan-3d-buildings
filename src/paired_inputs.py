"""Read pinned open datasets, including small ZIP ranges and large local extracts."""

import csv
import re
from hashlib import file_digest
from pathlib import Path
from tempfile import TemporaryFile
from time import sleep
from urllib.request import Request, urlopen

from source_index import ROOT

INDEX = ROOT / "docs/paired-inputs.csv"
FLAT = "https://data.source.coop/pacificspatial/flateau-2-0/flateau-v2-by-city/"
S3 = "https://virtual-shizuoka.s3.ap-northeast-1.amazonaws.com/"
FUKUOKA = "https://data.bodik.jp/dataset/c12793c3-c4cf-4f1e-8e1c-326dade90d0b/resource/"
ORIGINS = (
    FLAT,
    S3,
    "https://www.toshiseibi.metro.tokyo.lg.jp/",
    "https://catalog.data.metro.tokyo.lg.jp/api/3/action/package_show?id=t000008",
    "https://data.bodik.jp/api/3/action/package_show?id=400009_kisocho",
    FUKUOKA,
)
CHUNK = 1 << 20


def check_file(stream, record):
    size = stream.seek(0, 2)
    stream.seek(0)
    if (
        size != int(record["bytes"])
        or file_digest(stream, "sha256").hexdigest() != record["sha256"]
    ):
        raise ValueError(f"Source version mismatch: {record['filename']}")


def acquire(path, record):
    url = record["source_url"]
    size = int(record["bytes"])
    total = int(record["source_bytes"])
    if not url.startswith(ORIGINS) or not 0 < size <= 192 * CHUNK:
        raise ValueError(f"Unexpected source or size for {path.name}")
    headers = {"Accept-Encoding": "identity"}
    span = None
    if url.startswith(FUKUOKA):
        start = int(record["start"])
        if not (0 <= start < start + size <= total and size <= 262144):
            raise ValueError("Check the ZIP range")
        span = f"{start}-{start + size - 1}"
        headers["Range"] = "bytes=" + span
    elif record["start"] or total != size:
        raise ValueError("Unexpected partial file")

    # No partial dataset under its final filename if the source changed.
    sleep(0.65)
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryFile(dir=path.parent) as tmp:
        with urlopen(Request(url, headers=headers), timeout=120) as response:
            if span and (
                response.status != 206
                or response.headers.get("Content-Range") != f"bytes {span}/{total}"
            ):
                raise ValueError("Byte range unavailable or ZIP revised")
            left = size + 1
            while left:
                data = response.read(min(left, CHUNK))
                if not data:
                    break
                tmp.write(data)
                left -= len(data)
        check_file(tmp, record)
        tmp.seek(0)
        with path.open("xb") as out:
            while chunk := tmp.read(CHUNK):
                out.write(chunk)


def sources(cache, scopes, fetch=False, *, index=INDEX, names=None):
    found = {}
    with index.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            if not scopes.intersection(row["scope"].split("+")):
                continue
            name = row["filename"]
            if names is not None and name not in names:
                continue
            if not re.fullmatch(r"[a-zA-Z0-9_-]+\.[a-z0-9]+", name) or name in found:
                raise ValueError(f"Invalid or repeated source: {name}")
            file = Path(cache, name)
            if not file.is_file() and fetch:
                print("Fetch", name, row["bytes"], flush=True)
                acquire(file, row)
            else:
                with file.open("rb") as stream:
                    check_file(stream, row)
            found[name] = (file, row)
    if not found:
        raise ValueError("No matching inputs")
    return found
