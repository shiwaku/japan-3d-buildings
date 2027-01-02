"""Read versioned public inputs. No raw point clouds or elevation tiles."""

import csv
import json
from hashlib import sha256
from pathlib import Path
from time import sleep
from urllib.request import urlopen

import shapely as sh

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "docs/source-index.csv"
SURVEY_INDEX = ROOT / "docs/survey-inputs.csv"
DEM1 = "fgd_dem1a_area_dtil"
DEM5 = "fgd_dem5a_area_dtil"
POINTS = "3d_pcd_area_dtil"
LAYERS = (DEM1, DEM5, POINTS)


def inputs(cache, groups, fetch=False, *, index=INDEX):
    """Require a complete snapshot, including pinned tile names and digests."""
    selected = {}
    with index.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            if not groups.intersection(row["scope"].split("+")):
                continue
            name = row["filename"]
            if Path(name).name != name or name in selected:
                raise ValueError(f"Unexpected filename: {name}")
            path = cache / name
            if not path.is_file() and fetch:
                url = row["source_url"]
                if not url.startswith(
                    (
                        "https://maps.gsi.go.jp/xyz/",
                        "https://www.stat.go.jp/data/mesh/csv/",
                        "https://www.gsi.go.jp/common/",
                        "https://www.gsi.go.jp/shidou/data/record/",
                        "https://api.plateauview.mlit.go.jp/datacatalog/",
                        "https://service.gsi.go.jp/onestop/contents/screen/onestop/data/",
                        "https://service.gsi.go.jp/geolib/contents/screen/geolib/metadata/",
                        "https://www.city.munakata.lg.jp/kiji0037569/",
                        "https://data.source.coop/pacificspatial/flateau-2-0/flateau-v2-by-city/munakata-shi-40220/",
                        "https://data.source.coop/pacificspatial/flateau-2-0/flateau-v2-by-city/chino-shi-20214/",
                        "https://data.bodik.jp/dataset/",
                        "https://data.bodik.jp/ja/dataset/",
                    )
                ):
                    raise ValueError(f"Unexpected source: {url}")
                sleep(0.7)
                with urlopen(url, timeout=45) as res:
                    data = res.read(int(row["bytes"]) + 1)
                check_snapshot(row, data)
                cache.mkdir(exist_ok=True, parents=True)
                with path.open("xb") as out:
                    out.write(data)
            else:
                check_snapshot(row, path.read_bytes())
            selected[name] = path
    if not selected:
        raise ValueError("No matching index files")
    return selected


def check_snapshot(row, data):
    if len(data) != int(row["bytes"]) or sha256(data).hexdigest() != row["sha256"]:
        raise ValueError(
            f"{row['filename']} has changed. Review the upstream edition before use."
        )


def polygons(paths):
    for path in paths:
        collection = json.loads(path.read_bytes())
        if collection["type"] != "FeatureCollection" or not collection["features"]:
            raise ValueError(f"Unexpected coverage file: {path.name}")
        for feature in collection["features"]:
            shape = sh.geometry.shape(feature["geometry"])
            if shape.geom_type not in ("Polygon", "MultiPolygon") or shape.is_empty:
                raise ValueError(f"Unexpected coverage geometry: {path.name}")
            yield shape, feature["properties"]


def mesh3(row, col):
    """JIS X 0410 third mesh. Row and column use 30 and 45 arcseconds."""
    return f"{row // 80:02d}{col // 80:02d}{row // 10 % 8}{col // 10 % 8}{row % 10}{col % 10}"


def save(frame, path):
    path.parent.mkdir(exist_ok=True, parents=True)
    frame.to_csv(path, index=False, encoding="utf-8-sig", lineterminator="\n")
