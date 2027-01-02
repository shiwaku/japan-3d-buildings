"""Read pinned byte ranges of public ZIP files without fetching a complete archive."""

import csv
import re
import struct
from io import BytesIO
from pathlib import Path
from time import sleep
from urllib.request import Request, urlopen
from zipfile import ZipFile
from zlib import crc32, decompressobj

from source_index import ROOT, check_snapshot

INDEX = ROOT / "docs/archive-inputs.csv"
ALLOWED = {
    "07": "https://app.data4citizen.jp/data/10400001.zip",
    "29": "https://www.pref.nara.lg.jp/documents/22673/",
    "35": "https://yamaguchi-opendata.jp/ckan/dataset/74825ef9-5bca-4170-94e5-178fef432bb2/resource/",
    "38": "https://www.pref.ehime.jp//opendata-catalog/fs/",
}


def download(row):
    url = row["source_url"]
    if not url.startswith(ALLOWED[row["code"][:2]]):
        raise ValueError("Unexpected municipal data source")
    lo, hi, size = [int(row[k]) for k in ("start", "end", "source_bytes")]
    length = hi - lo + 1
    if not 0 <= lo <= hi < size or length != int(row["bytes"]) or length > 6_000_000:
        raise ValueError("Unexpected byte range")
    full = length == size
    if full and row["filename"] != "dir-sheets.xlsx":
        raise ValueError("Refusing to fetch a full municipal ZIP")
    headers = {"Accept-Encoding": "identity"}
    if not full:
        headers["Range"] = f"bytes={lo}-{hi}"
    sleep(0.8)
    with urlopen(Request(url, headers=headers), timeout=40) as response:
        if not full and (
            response.status != 206
            or response.headers.get("Content-Range") != f"bytes {lo}-{hi}/{size}"
        ):
            raise ValueError("Byte ranges unavailable or upstream ZIP changed")
        return response.read(length + 1)


def read_parts(cache, fetch=False, *, aizu_only=False):
    parts = {}
    with INDEX.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            if aizu_only and row["code"] != "07202":
                continue
            name = row["filename"]
            if (
                Path(name).name != name
                or name in parts
                or not re.fullmatch(
                    r"dir-(?:\d{5}(?:-(?:\d\d|bldg|info))?\.part|sheets\.xlsx)", name
                )
            ):
                raise ValueError(f"Invalid range file {name}")
            path = cache / name
            if not path.is_file() and fetch:
                data = download(row)
                check_snapshot(row, data)
                path.parent.mkdir(exist_ok=True, parents=True)
                with path.open("xb") as stream_out:
                    stream_out.write(data)
            else:
                check_snapshot(row, path.read_bytes())
            parts[name] = (path, row)
    return parts


def directory(raw, expected):
    """Check standard, single-disk ZIP end markers and directory size before listing."""
    pos = raw.rfind(b"PK\x05\x06")
    if pos < 0 or len(raw) - pos < 22:
        raise ValueError("Missing central directory")
    _, disk, base, n, count, size, offset, comment = struct.unpack_from(
        "<4s4H2LH", raw, pos
    )
    if (
        disk
        or base
        or n != count
        or not 0 < count < 65535
        or size > pos
        or pos + 22 + comment != len(raw)
        or offset + size + 22 + comment != expected
    ):
        raise ValueError("Incomplete or unsupported ZIP index")
    with ZipFile(BytesIO(raw), metadata_encoding="cp932") as z:
        entries = z.infolist()
    if len(entries) != count or len({r.filename for r in entries}) != count:
        raise ValueError("Mismatched ZIP index")
    # zipfile's header offsets refer to the local suffix. Restore the full offsets.
    for entry in entries:
        entry.header_offset += expected - len(raw)
        if not 0 <= entry.header_offset < offset:
            raise ValueError("Bad local header offset")
    return entries


def contents(parts, code):
    path, row = parts[f"dir-{code}.part"]
    return directory(path.read_bytes(), int(row["source_bytes"]))


def member(raw, start, entry):
    """Read only a selected local member and check its header, length and CRC."""
    if start < 0 or raw[start : start + 4] != b"PK\x03\x04":
        raise ValueError("Missing local file header")
    flags, method = struct.unpack_from("<HH", raw, start + 6)
    n, extra = struct.unpack_from("<HH", raw, start + 26)
    name = raw[start + 30 : start + 30 + n].decode("utf-8" if flags & 2048 else "cp932")
    if (
        name != entry.filename
        or flags != entry.flag_bits
        or flags & 1
        or method != entry.compress_type
        or method not in (0, 8)
        or entry.file_size > 10_000_000
    ):
        raise ValueError("Unexpected member name, format or size")
    offset = start + 30 + n + extra
    buf = raw[offset : offset + entry.compress_size]
    if len(buf) != entry.compress_size:
        raise ValueError("Truncated member")
    if method == 8:
        stream = decompressobj(-15)
        buf = stream.decompress(buf, entry.file_size + 1)
        if not stream.eof or stream.unused_data:
            raise ValueError("Invalid DEFLATE stream")
    if len(buf) != entry.file_size or crc32(buf) != entry.CRC:
        raise ValueError("Member checksum or size mismatch")
    return buf


def aizu_layers(parts):
    outer = contents(parts, "07202")
    directories = {}
    for number in ("06", "07", "08"):
        (nested,) = [
            e
            for e in outer
            if e.filename.startswith(number + "_") and e.filename.endswith(".zip")
        ]
        if nested.compress_type != 0:
            raise ValueError("Expected a stored nested ZIP")
        path, row = parts[f"dir-07202-{number}.part"]
        end = int(row["end"]) + 1
        if end != min(
            e.header_offset for e in outer if e.header_offset > nested.header_offset
        ):
            raise ValueError("Check nested archive boundary")
        directories[number] = directory(path.read_bytes(), nested.file_size)
    (doc,) = [e for e in outer if e.filename.endswith(".pdf")]
    path, row = parts["dir-07202-info.part"]
    if not member(
        path.read_bytes(), doc.header_offset - int(row["start"]), doc
    ).startswith(b"%PDF-"):
        raise ValueError("Check the survey overview")
    raw = parts["dir-07202-bldg.part"][0].read_bytes()
    n, extra = struct.unpack_from("<HH", raw, 26)
    if raw[:4] != b"PK\x03\x04" or raw[30 : 30 + n] != b"06_data.zip":
        raise ValueError("Missing survey ZIP header")
    shapes = {}
    for ext in ("dbf", "shp", "shx", "prj"):
        name = "/202501建物現況." + ext
        (first,) = [e for e in directories["06"] if e.filename.endswith(name)]
        (other,) = [e for e in directories["08"] if e.filename.endswith(name)]
        if first.CRC != other.CRC or first.file_size != other.file_size:
            raise ValueError("Reconcile survey and display copies")
        shapes[ext] = member(raw, 30 + n + extra + first.header_offset, first)
    return shapes
