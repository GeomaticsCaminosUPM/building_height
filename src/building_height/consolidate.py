"""Consolidate building heights and floor counts from several ranked sources.

Source columns (best to worst quality) are listed in :data:`PRIORITY`. The
final ``height`` of each building is the value of the best-ranked source that
has a valid value (>= ``min_height`` metres). A floor-count source ranked above
the best height source is converted with ``n_floors * floor_height``.
``n_floors`` comes from real floor counts when available, otherwise from
``height / floor_height``.

The ``overture_*`` and ``osm_*`` columns sit between ``survey_n_floors`` and
``gba_height`` (an assumption: crowd-sourced/model tags, better than global ML
estimates but worse than official or surveyed data).
"""

from __future__ import annotations

import warnings
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

PRIORITY: list[str] = [
    "photo_height",
    "cadaster_height",
    "vantor_height",
    "cadaster_n_floors",
    "survey_height",
    "survey_n_floors",
    "overture_height",
    "overture_n_floors",
    "osm_height",
    "osm_n_floors",
    "gba_height",
    "microsoft_height",
]
"""Height-like columns, best quality first. ``*_n_floors`` entries are floor counts."""

LEGACY_NAMES: dict[str, str] = {
    "drone_height": "photo_height",
    "dsm_height": "photo_height",
    "cadaster_height": "cadaster_height",
    "cadaster_n_floors": "cadaster_n_floors",
    "cadastre_height": "cadaster_height",
    "cadastre_n_floors": "cadaster_n_floors",
    "catastro_height": "cadaster_height",
    "catastro_n_floors": "cadaster_n_floors",
    "overture_num_floors": "overture_n_floors",
    "osm_levels": "osm_n_floors",
}
"""Old column names mapped to their normalized names."""

DEFAULT_FLOOR_HEIGHT = 2.9
MIN_FLOORS_FOR_MEDIAN = 50
FLOOR_COLUMNS = ("cadaster_n_floors", "survey_n_floors", "overture_n_floors", "osm_n_floors")
"""Floor-count sources in priority order, used for the ``n_floors`` column."""
REAL_FLOOR_COLUMNS = ("cadaster_n_floors", "survey_n_floors")
"""Reliable floor counts, the only ones used for the floor-height statistics."""
GOOD_HEIGHT_COLUMNS = ("photo_height", "cadaster_height", "vantor_height", "survey_height")
"""Reliable heights, the only ones used for the floor-height statistics (never GBA/Microsoft/Overture/OSM)."""


def _is_floor_col(col: str) -> bool:
    return col.endswith("_n_floors")


def normalize_height_columns(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Rename legacy height columns to the normalized names and coerce to numeric.

    If both a legacy and a normalized column exist, the normalized one wins and
    the legacy one only fills its gaps. A warning lists every rename.

    Args:
        gdf: Footprints, possibly with legacy columns such as ``drone_height``.

    Returns:
        A copy with normalized, numeric height columns (non-positive -> NaN).
    """
    out = gdf.copy()
    renamed = {}
    for old, new in LEGACY_NAMES.items():
        if old not in out.columns or old == new:
            continue
        old_vals = pd.to_numeric(out[old], errors="coerce")
        if new in out.columns:
            out[new] = pd.to_numeric(out[new], errors="coerce").fillna(old_vals)
            out = out.drop(columns=[old])
        else:
            out = out.rename(columns={old: new})
        renamed[old] = new
    if renamed:
        warnings.warn(
            "Renamed legacy height columns: "
            + ", ".join(f"{o} -> {n}" for o, n in renamed.items())
            + ". Use the normalized names in your files.",
            UserWarning,
            stacklevel=2,
        )
    for col in PRIORITY:
        if col in out.columns:
            vals = pd.to_numeric(out[col], errors="coerce").astype("float64")
            out[col] = vals.where(vals > 0)
    return out


def _fetch_gba(gdf: gpd.GeoDataFrame, cache_dir: Path) -> pd.Series:
    from building_height.remote.sources.gba import sample_gba_height

    tmp = gdf[["geometry"]].copy()
    tmp["id"] = np.arange(len(tmp)).astype(str)
    s = sample_gba_height(tmp.to_crs("EPSG:4326"), cache_dir / "gba")
    return pd.Series(s.reindex(tmp["id"]).to_numpy(), index=gdf.index, dtype="float64")


def _fetch_microsoft(gdf: gpd.GeoDataFrame, cache_dir: Path, min_overlap: float = 0.5) -> pd.Series:
    """Match Microsoft footprints to ``gdf`` by overlap and return their height."""
    from footprint_downloaders import get_source
    from shapely.geometry import box

    g4326 = gdf.to_crs("EPSG:4326")
    ms = get_source("microsoft").fetch(
        box(*g4326.total_bounds), cache_dir=cache_dir / "footprints", workers=2, verbose=False
    )
    res = pd.Series(np.nan, index=gdf.index, dtype="float64")
    if ms is None or len(ms) == 0 or "microsoft_height" not in ms:
        return res
    ms = ms[ms["microsoft_height"].notna() & (ms["microsoft_height"] > 0)]
    if ms.empty:
        return res
    utm = g4326.estimate_utm_crs()
    a = g4326[["geometry"]].to_crs(utm).reset_index(names="_i")
    b = ms[["microsoft_height", "geometry"]].to_crs(utm).reset_index(drop=True)
    pairs = gpd.sjoin(a, b, how="inner", predicate="intersects")
    if pairs.empty:
        return res
    other = b.geometry.loc[pairs["index_right"]].to_numpy()
    inter = pairs.geometry.intersection(gpd.GeoSeries(other, index=pairs.index, crs=utm)).area
    pairs = pairs.assign(_ov=inter / pairs.geometry.area, _h=b["microsoft_height"].loc[pairs["index_right"]].to_numpy())
    pairs = pairs[pairs["_ov"] >= min_overlap].sort_values("_ov", ascending=False)
    best = pairs.drop_duplicates("_i").set_index("_i")["_h"]
    res.loc[best.index] = best.to_numpy()
    return res


def complete_heights(
    gdf: gpd.GeoDataFrame,
    aoi=None,
    sources: tuple[str, ...] = ("gba", "microsoft"),
    cache_dir: str | Path = ".cache",
    min_height: float = 2.0,
    priority: list[str] | None = None,
) -> gpd.GeoDataFrame:
    """Add ``gba_height`` / ``microsoft_height`` for buildings lacking a better height.

    Only footprints with no valid value in any column ranked above ``gba_height``
    are looked up, and only the bounding box of those footprints is requested.
    Downloads are cached in ``cache_dir`` (GBA tiles, Microsoft quadkeys).
    A failing source only emits a warning. Existing values are never overwritten.

    Args:
        gdf: Footprints (any CRS; EPSG:4326 assumed if none).
        aoi: Unused for matching (footprint bounds are used); kept for API symmetry.
        sources: Subset of ``("gba", "microsoft")``, in the order to query.
        cache_dir: Cache root.
        min_height: Minimum valid height in metres.
        priority: Column priority (default :data:`PRIORITY`).

    Returns:
        GeoDataFrame copy with the requested ``*_height`` columns added/filled.
    """
    priority = priority or PRIORITY
    cache_dir = Path(cache_dir)
    out = normalize_height_columns(gdf)
    if out.crs is None:
        out = out.set_crs("EPSG:4326")
    better = [c for c in priority if c in out.columns and c not in ("gba_height", "microsoft_height")]
    valid = pd.DataFrame({c: out[c] >= min_height if not _is_floor_col(c) else out[c] >= 1 for c in better})
    fetchers = {"gba": ("gba_height", _fetch_gba), "microsoft": ("microsoft_height", _fetch_microsoft)}
    for name in sources:
        col, fn = fetchers[name]
        have_better = valid.any(axis=1) if better else pd.Series(False, index=out.index)
        if col in out.columns:
            have_better = have_better | (out[col] >= min_height)
        else:
            out[col] = np.nan
        todo = out.index[~have_better.to_numpy()]
        if len(todo) == 0:
            continue
        try:
            vals = fn(out.loc[todo], cache_dir)
        except Exception as exc:  # noqa: BLE001 - one source must not kill the others
            warnings.warn(f"{name} height download failed: {exc}", stacklevel=2)
            continue
        out.loc[todo, col] = vals.to_numpy()
        out[col] = out[col].where(out[col] > 0)
    return out


def consolidate_heights(
    gdf: gpd.GeoDataFrame,
    floor_height: float | None = None,
    min_height: float = 2.0,
    priority: list[str] | None = None,
) -> gpd.GeoDataFrame:
    """Build the final ``height`` and ``n_floors`` columns from ranked sources.

    ``height`` is taken per building from the best-ranked source with a valid
    value (below ``min_height`` is invalid). A ``*_n_floors`` source ranked above
    the best height source is converted: ``height = n_floors * floor_height``
    (``height_source`` names that column). ``n_floors`` is the first available of
    ``cadaster_n_floors``, ``survey_n_floors``, ``overture_n_floors``,
    ``osm_n_floors``, else ``round(height / floor_height)`` (at least 1).

    Floor height: ``floor_height`` if given; else the median ``height / n_floors``
    over buildings with a real floor count (cadaster/survey) AND a good-quality
    height (photo/cadaster/vantor/survey; never GBA, Microsoft, Overture or OSM)
    when there are at least 50 of them; else 2.9 m.

    Args:
        gdf: Footprints with any of the :data:`PRIORITY` columns.
        floor_height: Fixed floor height in metres (overrides the median rule).
        min_height: Heights below this are invalid (None).
        priority: Column priority (default :data:`PRIORITY`).

    Returns:
        GeoDataFrame copy with ``height``, ``height_source``, ``n_floors``
        (nullable Int64), ``n_floors_source``; ``attrs["floor_height"]``,
        ``attrs["floor_height_source"]`` ("user", "median" or "default") and
        ``attrs["floor_height_n"]`` (buildings used for the median).
    """
    priority = priority or PRIORITY
    out = normalize_height_columns(gdf)
    cols = [c for c in priority if c in out.columns]

    def best(columns, convert=None):
        val = pd.Series(np.nan, index=out.index, dtype="float64")
        src = pd.Series(None, index=out.index, dtype="object")
        for c in columns:
            v = out[c].astype("float64")
            if _is_floor_col(c):
                if convert is None:
                    continue
                v = v.where(v >= 1) * convert
            ok = val.isna() & (v >= min_height)
            val[ok] = v[ok]
            src[ok] = c
        return val, src

    # Floor height from reliable floor counts paired with reliable heights only.
    real = [c for c in REAL_FLOOR_COLUMNS if c in out.columns]
    real_n = pd.Series(np.nan, index=out.index, dtype="float64")
    for c in real:
        real_n = real_n.fillna(out[c].where(out[c] >= 1))
    good_h, _ = best([c for c in GOOD_HEIGHT_COLUMNS if c in out.columns])
    ratio = (good_h / real_n).dropna()
    if floor_height is not None:
        fh, fh_src = float(floor_height), "user"
    elif len(ratio) >= MIN_FLOORS_FOR_MEDIAN:
        fh, fh_src = float(ratio.median()), "median"
    else:
        fh, fh_src = DEFAULT_FLOOR_HEIGHT, "default"

    height, hsrc = best(cols, convert=fh)
    out["height"] = height
    out["height_source"] = hsrc
    nf_src = pd.Series(None, index=out.index, dtype="object")
    nf = pd.Series(np.nan, index=out.index, dtype="float64")
    for c in (c for c in FLOOR_COLUMNS if c in out.columns):
        ok = nf.isna() & (out[c] >= 1)
        nf[ok] = out[c][ok].round()
        nf_src[ok] = c
    derived = nf.isna() & height.notna()
    nf[derived] = np.maximum(1, (height[derived] / fh).round())
    nf_src[derived] = "height"
    out["n_floors"] = nf.astype("Int64")
    out["n_floors_source"] = nf_src
    out.attrs["floor_height"] = fh
    out.attrs["floor_height_source"] = fh_src
    out.attrs["floor_height_n"] = int(len(ratio))
    return out
