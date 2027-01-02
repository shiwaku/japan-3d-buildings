"""Join PLATEAU delivery metadata to the inventory, without downloading city files."""

import argparse
import json
from collections import defaultdict
from pathlib import Path

import pandas as pd

from municipal_mesh import CODE, municipal_index
from source_index import inputs, save

API = "https://api.plateauview.mlit.go.jp/datacatalog/"


def single(entries, key):
    values = {e[key] for e in entries}
    if len(values) != 1:
        raise ValueError(f"Check inconsistent {key} in {entries[0]['city_code']}")
    return values.pop()


def city_name(row):
    return row["city"].replace("\u200b", "").strip()


def build(catalog, index):
    models = defaultdict(list)
    packages = {}
    for entry in catalog["datasets"]:
        code = entry["city_code"]
        if entry["type_en"] == "bldg" and code in index:
            if entry["format"] != "3D Tiles" or entry["lod"] not in (
                "1",
                "2",
                "3",
                "4",
            ):
                raise ValueError(f"Check building format for {code}")
            models[code].append(entry)
    for pkg in catalog["citygml"]:
        code = pkg["city_code"]
        if code in index and "bldg" in pkg["feature_types"]:
            if code in packages or code not in models:
                raise ValueError(f"Check package coverage for {code}")
            packages[code] = pkg
    result = []
    for code, buildings in sorted(models.items()):
        city = index[code]
        pkg = packages.get(code)
        entries = buildings + ([pkg] if pkg is not None else [])
        names = {city_name(e) for e in entries}
        test = names == {city["市区町村"] + "（テスト）"}
        if (not test and names != {city["市区町村"]}) or single(
            entries, "pref"
        ) != city["都道府県"]:
            raise ValueError(f"Wrong city label for {code}")
        year = single(entries, "year")
        lod1 = [e for e in buildings if e["lod"] == "1"]
        wards = sorted({e["ward_code"] for e in lod1 if e["ward_code"]})
        if not lod1 or (wards and not all(e["ward_code"] for e in lod1)):
            raise ValueError(f"Check LOD1 scope for {code}")
        if pkg and pkg["composite_url"] != f"{API}citygml/{code}-{year}/citygml.zip":
            raise ValueError(f"Unexpected package link for {code}")
        if not all(
            (e.get("composite_url") or "").startswith(API + "3dtiles/") for e in lod1
        ):
            raise ValueError(f"Missing LOD1 endpoint for {code}")
        old = city["リンク末尾の年"]
        row = {k: city[k] for k in (CODE, "都道府県", "市区町村")}
        row.update(
            {
                "照合": "テスト表記" if test else "一致",
                "一覧URL年": old,
                "整備年度": year,
                "建築物登録年度": single(buildings, "registration_year"),
                "建築物仕様": single(buildings, "spec"),
                "建築物LOD": "・".join(sorted({e["lod"] for e in buildings})),
                "LOD1配信単位": "区別" if wards else "自治体別",
                "LOD1区コード": "・".join(wards),
                "CityGML登録年度": pkg["registration_year"] if pkg else "",
                "CityGML仕様": pkg["spec"] if pkg else "",
                "CityGML地形": "収録"
                if pkg and "dem" in pkg["feature_types"]
                else ("記載なし" if pkg else "未確認"),
                "ZIPバイト数": str(pkg["file_size"]) if pkg else "",
                "建物を含むCityGML": pkg["composite_url"] if pkg else "",
                "CityGML未確認時のLOD1": "" if pkg else lod1[0]["composite_url"],
            }
        )
        result.append(row)
    return pd.DataFrame(result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=Path("work/sources"))
    parser.add_argument(
        "--fetch", action="store_true", help="Fetch the public dataset list only"
    )
    parser.add_argument("--out", type=Path, default=Path("work/check"))
    args = parser.parse_args()
    path = inputs(args.cache, {"plateau"}, args.fetch)["plateau-datasets.json"]
    df = build(json.loads(path.read_bytes()), municipal_index())
    save(df, args.out / "plateau-buildings.csv")
    print(df.groupby(["照合", "CityGML地形"]).size().to_string())
    print(
        df.loc[df["一覧URL年"].eq(""), [CODE, "市区町村", "整備年度"]].to_string(
            index=False
        )
    )
