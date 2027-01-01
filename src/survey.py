"""Survey normalization and shape-only matching. All overlay calculations use metres."""

import argparse
from pathlib import Path
from zipfile import ZipFile

import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio
import shapely as sh


def extract_shape(src, dst):
    """Unpack only the component files, ignoring archive paths."""
    dst = Path(dst)
    dst.mkdir(parents=True, exist_ok=True)
    with ZipFile(src, metadata_encoding="cp932") as f:
        shp = [p for p in f.namelist() if p.lower().endswith(".shp")]
        if len(shp) != 1:
            raise ValueError(f"Expected exactly one .shp. Found {shp}")
        for p in f.namelist():
            if p[:-4] == shp[0][:-4] and p[-4:].lower() in {
                ".shp",
                ".shx",
                ".prj",
                ".cpg",
                ".dbf",
            }:
                (dst / ("survey" + p[-4:].lower())).write_bytes(f.read(p))
    return dst / "survey.shp"


def kagawa_rule(n):
    n = np.asarray(n, float)
    return np.where(
        (n > 0) & (n < 250), n * np.select([n == 1, n == 2], [5.06, 4.02], 3.21), np.nan
    )


def kagawa(path, code="37201", *, details=False):
    cols = ["ID", "市町番号", "地上階数", "建物高さ1", "調査年", "建物用途"]
    if details:
        cols.extend(["調査区番号", "調査区名", "建物構造"])
    g = pyogrio.read_dataframe(
        path,
        columns=cols,
        fid_as_index=True,
        use_arrow=True,
        where=f'"市町番号" = {int(code)}',
    )
    g["src_fid"] = g.index.astype("int64")
    g = g.reset_index(drop=True)
    g = g.rename(
        columns={
            "ID": "source_id",
            "市町番号": "admin_code",
            "地上階数": "storeys",
            "建物高さ1": "attr_h_m",
            "調査年": "survey_year",
            "建物用途": "usage_local",
            "調査区番号": "district_code",
            "調査区名": "district",
            "建物構造": "structure_local",
        }
    )
    g["admin_code"] = g.admin_code.astype(str)
    g["source_id"] = g.source_id.astype(str)
    g["survey_year"] = pd.to_numeric(g["survey_year"], errors="coerce").astype("Int16")
    g["est_h_m"] = g.attr_h_m.astype(float).where(g.attr_h_m > 0)
    g["rule_h_m"] = kagawa_rule(g.storeys)
    g["method"] = "kagawa_storey_attribute"
    return g


def repair(g):
    g = g.copy()
    geos = g.geometry.to_numpy().copy()
    bad = ~sh.is_valid(geos)
    geos[bad] = sh.make_valid(geos[bad])
    for k in np.flatnonzero(bad):
        if not sh.get_type_id(geos[k]) in (3, 6):
            parts = [p for p in sh.get_parts(geos[k]) if sh.get_type_id(p) in (3, 6)]
            geos[k] = sh.union_all(parts) if parts else None
    g["geom_repaired"] = bad
    g["geom_ok"] = (
        sh.is_valid(geos) & (sh.area(geos) > 0) & np.isin(sh.get_type_id(geos), [3, 6])
    )
    g.geometry = geos
    return g


def best_scores(g, r):
    """Match by reciprocal maximum polygon IoU. Heights and floor counts play no role."""
    if (
        g.crs != r.crs
        or not g.crs.is_projected
        or g.crs.axis_info[0].unit_name != "metre"
    ):
        raise ValueError("Use a common metric projected CRS for both layers")
    if not g.index.equals(pd.RangeIndex(len(g))) or not r.index.equals(
        pd.RangeIndex(len(r))
    ):
        raise ValueError("Inputs need dense indexes")
    a = g.geometry.to_numpy()
    b = r.geometry.to_numpy()
    aa = sh.area(a)
    ba = sh.area(b)
    tree = sh.STRtree(b)
    scores = []
    for start in range(0, len(a), 10000):
        i, j = tree.query(a[start : start + 10000], predicate="intersects")
        i += start
        valid = g.geom_ok.to_numpy()[i] & r.geom_ok.to_numpy()[j]
        i, j = i[valid], j[valid]
        if not len(i):
            continue
        ar = sh.area(sh.intersection(a[i], b[j]))
        x = ar / (aa[i] + ba[j] - ar)
        k = x > 0
        scores.append(pd.DataFrame({"i": i[k], "j": j[k], "iou": x[k]}))
    if not scores:
        return pd.DataFrame(columns=["i", "j", "iou", "mutual", "other_iou"])
    p = pd.concat(scores, ignore_index=True).sort_values(
        ["iou", "i", "j"], ascending=[False, True, True]
    )
    ab = p.drop_duplicates("i").copy()
    ba = p.drop_duplicates("j")
    ab["mutual"] = ab.index.isin(ba.index)
    # Save the highest competing score from either side, including tie cases.
    a2 = p[p.duplicated("i")].drop_duplicates("i").set_index("i").iou
    b2 = p[p.duplicated("j")].drop_duplicates("j").set_index("j").iou
    ab["other_iou"] = np.maximum(ab.i.map(a2).fillna(0), ab.j.map(b2).fillna(0))
    return ab


def compare(g, ref, epsg):
    g = repair(g.to_crs(epsg).reset_index(drop=True))
    r = repair(ref.to_crs(epsg).reset_index(drop=True))
    m = best_scores(g, r)
    g["area_m2"] = g.area
    g["ref_key"] = g.index.map(m.set_index("i").j)
    for col in ["iou", "other_iou", "mutual"]:
        g[col] = g.index.map(m.set_index("i")[col])
    g["mutual"] = g.mutual.eq(True)
    g["pair_ok"] = g.mutual & (g.iou >= 0.80) & (g.other_iou < 0.50)
    # Keep the nearest overlap for auditing even if not eligible for metrics.
    for col in [
        "gml_id",
        "ref_valid",
        "ref_h_m",
        "height_type",
        "ref_floor_m",
        "ref_roof_m",
        "mesh",
        "ref_storeys",
        "ref_usage",
    ]:
        g[col] = g.ref_key.map(r[col])
    g = g.drop(columns="ref_key")
    g["ref_valid"] = g.ref_valid.eq(True)
    g["use_main"] = (
        g.pair_ok & g.est_h_m.notna() & g.ref_valid & g.height_type.isin(["2", "6"])
    )
    g["err_m"] = (g.est_h_m - g.ref_h_m).where(g.use_main)
    g["rule_err_m"] = (g.rule_h_m - g.ref_h_m).where(g.use_main)
    g["status"] = np.select(
        [
            ~g.geom_ok,
            g.est_h_m.isna(),
            g.iou.isna(),
            ~g.pair_ok,
            ~g.ref_valid,
            ~g.height_type.isin(["2", "6"]),
        ],
        [
            "invalid_geometry",
            "height_missing",
            "no_overlap",
            "weak_or_ambiguous_match",
            "no_lod1",
            "ref_excluded",
        ],
        "compared",
    )
    assert g[g.pair_ok].gml_id.is_unique
    print(g.status.value_counts().to_dict(), flush=True)
    print(
        "mutual matches",
        g.mutual.sum(),
        "main pairs",
        g.use_main.sum(),
        "MAE",
        g.err_m.abs().mean(),
        "median abs.",
        g.err_m.abs().median(),
        "P90 abs.",
        g.err_m.abs().quantile(0.90),
        flush=True,
    )
    return g


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("zip", type=Path)
    p.add_argument("reference", type=Path)
    p.add_argument("out", type=Path)
    a = p.parse_args()
    path = extract_shape(a.zip, a.out.parent / "kagawa")
    g = kagawa(path)
    print("survey", g.crs, len(g), "missing", g.est_h_m.isna().sum(), flush=True)
    compare(g, gpd.read_parquet(a.reference), 6672).to_parquet(
        a.out, index=False, compression="zstd", schema_version="1.0.0"
    )
