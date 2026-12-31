"""Independent floor count trial. The Kagawa schedule is a transfer test, not a Shimada standard."""

import argparse
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio

from survey import compare, kagawa_rule


def shimada(archive, work):
    work.mkdir(parents=True, exist_ok=True)
    with ZipFile(archive, metadata_encoding="cp932") as z:
        raw = z.read(next(k for k in z.namelist() if k.endswith("/01_GISデータ.zip")))
    with ZipFile(BytesIO(raw), metadata_encoding="cp932") as k:
        shape = next(n for n in k.namelist() if n.endswith("/kaoku/kaoku.shp"))
        for ext in [".shp", ".shx", ".prj", ".dbf"]:
            (work / ("kaoku" + ext)).write_bytes(k.read(shape[:-4] + ext))
        # Verify the interpretation against the source processing history, not against PLATEAU.
        x = k.read(shape + ".xml").decode("utf-8")
        if "KAISU1 !地上階数!" not in x or "KAISU1 999 " not in x:
            raise ValueError(
                "Please check KAISU1 and the 999 flag in the new metadata."
            )
    g = pyogrio.read_dataframe(
        work / "kaoku.shp",
        encoding="cp932",
        columns=["YOUTO", "KAISU1"],
        use_arrow=True,
        fid_as_index=True,
    )
    g["src_fid"] = g.index.astype("int64")
    g["source_id"] = g.src_fid.astype(str)
    g = g.reset_index(drop=True)
    if g.crs.to_epsg() != 2450:
        raise ValueError("Unexpected local CRS")
    g["admin_code"] = "22209"
    g["usage_local"] = g.YOUTO.astype(str)
    g["storeys"] = g.KAISU1.where(g.KAISU1.between(1, 249)).astype("Int16")
    g["survey_year"] = pd.array([None] * len(g), dtype="Int16")
    g["attr_h_m"] = np.nan
    g["rule_h_m"] = kagawa_rule(g.storeys.to_numpy(dtype="float64", na_value=np.nan))
    g["est_h_m"] = g.rule_h_m
    g["method"] = "shimada_storeys_kagawa_coeff"
    return g.drop(columns=["YOUTO", "KAISU1"])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("archive", type=Path)
    p.add_argument("ref", type=Path)
    p.add_argument("out", type=Path)
    a = p.parse_args()
    g = shimada(a.archive, a.out.parent / "shimada")
    print("survey", g.crs, len(g), "missing", g.est_h_m.isna().sum(), flush=True)
    compare(g, gpd.read_parquet(a.ref), 6676).to_parquet(
        a.out, index=False, compression="zstd", schema_version="1.0.0"
    )
