"""Fetch the four pilot tiles or the three separate small-building check tiles."""

import argparse
import os
import time
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

TILES = ("08OD3124", "08OD3196", "08OD3215", "08OD2173")
EXTRA = ("08OD4106", "08OD2174", "08OD3154")
ROOT = "https://virtual-shizuoka.s3.ap-northeast-1.amazonaws.com/2021/LP/Original/08/OD"
FOLDER = Path("work/shimada_lp/original")
MIB = 1024 * 1024


def source_url(tile):
    if tile not in TILES + EXTRA:
        raise ValueError(f"Unknown pilot tile {tile}")
    return f"{ROOT}/{tile[4:6]}/{tile}.zip"


def download(tile, limit):
    dest = FOLDER / f"{tile}.zip"
    if dest.exists():
        with ZipFile(dest) as z:
            print("cached", tile, dest.stat().st_size, z.namelist()[:3], flush=True)
        return dest.stat().st_size
    temp = dest.with_suffix(".zip.part")
    with urlopen(source_url(tile), timeout=60) as response:
        size = int(response.headers["Content-Length"])
        if not 0 < size <= limit:
            raise ValueError(f"Unexpected download size for {tile}: {size}")
        print("fetching", tile, size, flush=True)
        # Write a single archive at a time. Never replace an existing input.
        with temp.open("xb") as f:
            try:
                while f.tell() < size:
                    chunk = response.read(min(MIB, size - f.tell()))
                    if not chunk:
                        raise EOFError(f"Short read: {tile}")
                    f.write(chunk)
                    time.sleep(0.025)
            except BaseException:
                f.close()
                temp.unlink(missing_ok=True)
                raise
    with ZipFile(temp) as z:
        print(
            "saved",
            tile,
            [(i.filename, i.file_size) for i in z.infolist()[:3]],
            flush=True,
        )
    temp.rename(dest)
    return size


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--extra", action="store_true", help="Only the three additional sheets"
    )
    args = parser.parse_args()
    if os.name == "nt":
        import ctypes

        ctypes.windll.kernel32.SetPriorityClass(
            ctypes.windll.kernel32.GetCurrentProcess(), 0x40
        )
    FOLDER.mkdir(exist_ok=True, parents=True)
    remaining = 640 * MIB
    for tile in EXTRA if args.extra else TILES:
        remaining -= download(tile, min(remaining, 192 * MIB))


if __name__ == "__main__":
    main()
