"""Summarize the eight Kagawa municipalities from the pilot's 4市5町 shapefile."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd
import pyogrio
import shapely as sh

from survey import extract_shape, kagawa_rule

ROOT = Path(__file__).resolve().parents[1]


def audit(path, out):
    if path.suffix.lower() == ".zip":
        with TemporaryDirectory() as tmp:
            return audit(extract_shape(path, tmp), out)
    out.mkdir(exist_ok=True, parents=True)
    inventory = pd.read_csv(ROOT / "docs/building-polygon-inventory.csv")
    focus = inventory.loc[
        inventory["都道府県"].eq("香川県")
        & inventory["高さ"].eq("係数推定")
        & inventory["PLATEAU掲載名との一致"].eq("該当なし")
    ]
    names = focus.set_index("市区町村コード")["市町名"].to_dict()
    columns = [
        "市町番号",
        "市町名",
        "調査年",
        "ID",
        "地上階数",
        "建物高さ1",
        "建物用途",
        "建物構造",
    ]
    # Keep geometry objects for just one municipality at a time. Preserve exact
    # normalized keys across municipal boundaries when screening duplicate rows.
    parts = []
    for code, name in sorted(names.items()):
        g = pyogrio.read_dataframe(
            path, columns=columns, use_arrow=True, where=f'"市町番号" = {int(code)}'
        )
        if (
            g.empty
            or g.crs.to_epsg() != 6672
            or not g["市町名"].eq(name).all()
            or not g["市町番号"].eq(code).all()
            or g["ID"].duplicated().any()
        ):
            raise ValueError(f"Check source records for {code}")
        geoms = g.geometry.to_numpy()
        area = sh.area(geoms)
        valid = (
            sh.is_valid(geoms)
            & np.isin(sh.get_type_id(geoms), [3, 6])
            & (area > 0)
            & np.isfinite(area)
        )
        part = pd.DataFrame(g[columns]).copy()
        part["_valid"] = valid
        part["_key"] = pd.Series(sh.to_wkb(sh.normalize(geoms)), index=g.index).where(
            valid
        )
        parts.append(part)
        print(code, len(part), flush=True)
        del g, geoms
    if len(names) != 8:
        raise ValueError("Expected the original eight municipalities")
    d = pd.concat(parts, ignore_index=True)
    del parts
    good = d.pop("_valid")
    keys = d.pop("_key")
    duplicate = keys.duplicated(keep=False) & good
    floor_h = kagawa_rule(d["地上階数"])
    has_floor = np.isfinite(floor_h)
    h = d["建物高さ1"]
    positive = (h > 0) & np.isfinite(h)
    mismatch = positive & has_floor & ((h - floor_h).abs() > 0.5)
    tall = (d["地上階数"] > 15) & d["建物構造"].eq("木造・土蔵造")
    review = ~good | duplicate | mismatch | tall | (positive & ~has_floor)
    candidate = positive & ~review
    d["外形有効"] = good
    d["地上階数あり"] = has_floor
    d["高さあり"] = positive
    d["高さなし"] = ~positive
    d["階数のみ"] = ~positive & has_floor
    d["両方なし"] = ~positive & ~has_floor
    d["外形重複行"] = duplicate
    d["高さのみ"] = positive & ~has_floor
    d["係数との差が0.5m超"] = mismatch
    d["木造等で16階以上"] = tall
    d["高さあり要確認"] = positive & review
    d["試作候補"] = candidate
    fields = d.columns[d.columns.get_loc("外形有効") :]
    group = ["市町番号", "市町名", "調査年"]
    groups = d.groupby(group, dropna=False)
    table = groups[list(fields)].sum()
    table.insert(0, "総件数", groups.size())
    table = table.reset_index()
    total = {"市町番号": "", "市町名": "8市町計", "調査年": ""}
    total.update(table.iloc[:, 3:].sum().to_dict())
    table = pd.concat([table, pd.DataFrame([total])], ignore_index=True)
    for field in ["高さあり", "試作候補"]:
        table[field + "率(%)"] = (100 * table[field] / table["総件数"]).round(2)
    assert (
        table["総件数"]
        == table["試作候補"]
        + table["高さあり要確認"]
        + table["階数のみ"]
        + table["両方なし"]
    ).all()
    assert keys.loc[candidate].is_unique
    table.to_csv(
        out / "kagawa_candidates.csv",
        index=False,
        encoding="utf-8-sig",
        lineterminator="\n",
    )
    print(table.iloc[-1].to_string())


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("survey", type=Path)
    p.add_argument("--out", type=Path, default=Path("work/check"))
    args = p.parse_args()
    audit(args.survey, args.out)
