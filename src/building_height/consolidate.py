"""Consolidate building heights and floor counts from several ranked sources.

**Column naming.** A source column is ``<source>_<quantity>``: ``height`` is metres, ``nFloors`` is a
count of floors. ``<source>`` says where the value comes from: ``survey_`` (field survey), ``cadaster_``
(cadaster), ``photo_`` (photogrammetry: drone or aerial photos, point clouds, lidar), ``vantor_``
(Vantor), ``overture_``, ``osm_``, ``gba_`` and ``microsoft_`` (open datasets).

**Two priority lists**, best source first, both user-configurable:

- :data:`PRIORITY` (``height_priority``): which columns decide ``height``. The first valid value wins.
- :data:`N_FLOORS_PRIORITY` (``n_floors_priority``): which columns decide ``nFloors``.

A column listed in ``n_floors_priority`` is a **floor count**. If it also appears in ``height_priority`` it
takes part in the height ranking at that position, converted with ``nFloors * floor_height`` (that is how
``cadaster_nFloors`` ranks between ``vantor_height`` and ``survey_height``). A column listed only in
``height_priority`` is a **height in metres**; it feeds ``nFloors`` only as the last resort
``height / floor_height``.
"""

from __future__ import annotations

import re
import warnings
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

PRIORITY: list[str] = [
    "photo_height",
    "cadaster_height",
    "vantor_height",
    "cadaster_nFloors",
    "survey_height",
    "survey_nFloors",
    "overture_height",
    "overture_nFloors",
    "osm_height",
    "osm_nFloors",
    "gba_height",
    "microsoft_height",
]
"""Default ``height_priority``, best first. Entries that are also in :data:`N_FLOORS_PRIORITY` are floor counts."""

N_FLOORS_PRIORITY: list[str] = ["cadaster_nFloors", "survey_nFloors", "overture_nFloors", "osm_nFloors"]
"""Default ``n_floors_priority``, best first: every entry is a count of floors."""

LEGACY_NAMES: dict[str, str] = {
    "drone_height": "photo_height",
    "dsm_height": "photo_height",
    "cadastre_height": "cadaster_height",
    "catastro_height": "cadaster_height",
    "overture_num_floors": "overture_nFloors",
    "osm_levels": "osm_nFloors",
    "cadastre_n_floors": "cadaster_nFloors",
    "catastro_n_floors": "cadaster_nFloors",
}
"""Old column names mapped to their normalized names. Any ``<prefix>_n_floors`` is also renamed to ``<prefix>_nFloors``."""

DEFAULT_FLOOR_HEIGHT = 2.9
MIN_FLOORS_FOR_MEDIAN = 50
FLOOR_COLUMNS = tuple(N_FLOORS_PRIORITY)
"""Backward-compatible alias of :data:`N_FLOORS_PRIORITY`."""
REAL_FLOOR_COLUMNS = ("cadaster_nFloors", "survey_nFloors", "overture_nFloors", "osm_nFloors")
"""Default trusted floor counts for the floor-height statistics (cadaster, survey, Overture and OSM)."""
GOOD_HEIGHT_COLUMNS = (
    "photo_height", "cadaster_height", "vantor_height", "survey_height", "overture_height", "osm_height",
)
"""Default reliable heights for the floor-height statistics: measured or mapped heights, never the modelled
GBA / Microsoft heights."""


SOURCE_NAMES: dict[str, str] = {
    "photo": "photo",
    "cadaster": "cadaster",
    "vantor": "vantor",
    "survey": "user_survey",
    "overture": "overture",
    "osm": "osm",
    "gba": "gba",
    "microsoft": "microsoft",
}
"""Column prefix -> source name written to ``heightSource`` / ``nFloorsSource``. Any other prefix is ``user_survey``."""


def source_of(column: str, source_names: dict[str, str] | None = None) -> str:
    """Name of the source behind a height / floor-count column.

    The prefix before the first underscore is looked up in :data:`SOURCE_NAMES` (merged with
    ``source_names``); an unknown prefix is your own data, hence ``"user_survey"``. ``source_names`` keys
    may be a full column name (``"lidar_height"``) or a prefix (``"lidar"``); a column name wins.
    """
    names = {**SOURCE_NAMES, **(source_names or {})}
    if column in names:
        return names[column]
    return names.get(column.split("_", 1)[0], "user_survey")


def resolve_priorities(
    height_priority: list[str] | None = None, n_floors_priority: list[str] | None = None
) -> tuple[list[str], list[str], set[str]]:
    """Resolve the two priority lists and which columns are floor counts.

    Args:
        height_priority: Columns that decide ``height``, best first (default :data:`PRIORITY`).
        n_floors_priority: Columns that decide ``nFloors``, best first; each is a count of floors
            (default :data:`N_FLOORS_PRIORITY`).

    Returns:
        ``(height_priority, n_floors_priority, counts)`` where ``counts`` is the set of floor-count
        columns: exactly the ``n_floors_priority`` entries. With the default ``n_floors_priority``, a
        ``*_nFloors`` column found in a custom ``height_priority`` is also taken as a count (and appended
        to ``n_floors_priority``). With a custom ``n_floors_priority`` the lists are authoritative: a
        ``*_nFloors`` column missing from it is treated as metres and a warning says so.
    """
    hp = list(PRIORITY if height_priority is None else height_priority)
    if n_floors_priority is None:
        nfp = list(N_FLOORS_PRIORITY)
        nfp += [c for c in hp if c.endswith("_nFloors") and c not in nfp]
    else:
        nfp = list(n_floors_priority)
        odd = [c for c in hp if c.endswith("_nFloors") and c not in nfp]
        if odd:
            warnings.warn(
                f"{odd} end with '_nFloors' but are not in n_floors_priority: they are treated as heights in "
                "metres. Add them to n_floors_priority if they are floor counts.",
                UserWarning,
                stacklevel=3,
            )
    return hp, nfp, set(nfp)


_SOURCE_COLUMN = re.compile(r"^[A-Za-z0-9]+_(height|nFloors)$")


def append_unlisted(
    columns: list[str], hp: list[str], nfp: list[str], counts: set[str]
) -> tuple[list[str], list[str], set[str]]:
    """Append ``*_height`` / ``*_nFloors`` columns found in the data but in neither list (one warning).

    The priority comes only from the lists; an unlisted column is never ranked by its prefix. It goes last
    (a ``_nFloors`` column is a count: it joins ``n_floors_priority`` and is converted in ``height_priority``).
    """
    known = set(hp) | set(nfp)
    extra = [c for c in columns if _SOURCE_COLUMN.match(c) and c not in known]
    if extra:
        warnings.warn(
            f"{extra} found but not in height_priority / n_floors_priority: listed last; "
            "add them to the lists to choose their rank.",
            UserWarning,
            stacklevel=3,
        )
    hp, nfp = list(hp), list(nfp)
    for c in extra:
        hp.append(c)
        if c.endswith("_nFloors"):
            nfp.append(c)
    return hp, nfp, set(nfp)


def normalize_height_columns(gdf: gpd.GeoDataFrame, columns: list[str] | None = None) -> gpd.GeoDataFrame:
    """Rename legacy height columns to the normalized names and coerce to numeric.

    If both a legacy and a normalized column exist, the normalized one wins and
    the legacy one only fills its gaps. A warning lists every rename.

    Args:
        gdf: Footprints, possibly with legacy columns such as ``drone_height``.
        columns: Extra (custom) height or floor-count columns to coerce to numeric; the default
            priority columns are always coerced.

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
    for old in [c for c in out.columns if isinstance(c, str) and c.endswith("_n_floors")]:
        new = old[: -len("_n_floors")] + "_nFloors"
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
    for col in dict.fromkeys([*PRIORITY, *N_FLOORS_PRIORITY, *(columns or [])]):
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
    height_priority: list[str] | None = None,
    n_floors_priority: list[str] | None = None,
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
        height_priority: Columns that decide ``height``, best first (default :data:`PRIORITY`).
        n_floors_priority: Floor-count columns, best first (default :data:`N_FLOORS_PRIORITY`).
        priority: Deprecated alias of ``height_priority``.

    Returns:
        GeoDataFrame copy with the requested ``*_height`` columns added/filled.
    """
    if priority is not None and height_priority is not None:
        raise ValueError("pass height_priority or priority, not both")
    priority, _, counts = resolve_priorities(height_priority or priority, n_floors_priority)
    cache_dir = Path(cache_dir)
    out = normalize_height_columns(gdf, columns=[*priority, *[c for c in gdf.columns if _SOURCE_COLUMN.match(str(c))]])
    priority, _, counts = append_unlisted(list(out.columns), priority, [c for c in counts], counts)
    if out.crs is None:
        out = out.set_crs("EPSG:4326")
    better = [c for c in priority if c in out.columns and c not in ("gba_height", "microsoft_height")]
    valid = pd.DataFrame({c: out[c] >= min_height if c not in counts else out[c] >= 1 for c in better})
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
    height_priority: list[str] | None = None,
    n_floors_priority: list[str] | None = None,
    good_heights: list[str] | None = None,
    good_n_floors: list[str] | None = None,
    priority: list[str] | None = None,
    source_names: dict[str, str] | None = None,
) -> gpd.GeoDataFrame:
    """Build the final ``height`` and ``nFloors`` columns from ranked sources.

    ``height`` is taken per building from the best-ranked column of ``height_priority`` with a valid
    value (below ``min_height`` is invalid). A column that is also in ``n_floors_priority`` is a floor
    count and is converted: ``height = nFloors * floor_height``. ``heightSource`` is the NAME OF THE SOURCE
    of the winning column (``photo``, ``cadaster``, ``vantor``, ``user_survey``, ``overture``, ``osm``, ``gba``,
    ``microsoft``; see :func:`source_of`) and ``heightColumn`` is that column. ``nFloors`` is the first valid
    count of ``n_floors_priority`` (``nFloorsSource`` = its source name, ``nFloorsColumn`` = the column),
    else ``round(height / floor_height)`` (at least 1) with ``nFloorsSource = nFloorsColumn = "height"``.

    **Priority rule.** The order comes ONLY from the two lists. A ``<prefix>_height`` / ``<prefix>_nFloors``
    column that is in the data but in neither list (for example your own ``lidar_height``) is not ranked by
    its prefix: it is appended after the listed columns, one warning names it, and its source name is
    ``user_survey`` (or what ``source_names`` says). Put it in the list to choose its rank.

    **Floor height.** ``floor_height`` if given; else the median of ``height / nFloors`` over the buildings
    that have a trusted count (``good_n_floors``: cadaster, survey, Overture, OSM) AND a trusted height
    (``good_heights``: photo, cadaster, vantor, survey, Overture, OSM; never the modelled GBA / Microsoft
    heights) when there are at least 50 such buildings; else 2.9 m. Pass your own lists for other columns.

    Args:
        gdf: Footprints with any of the priority columns.
        floor_height: Fixed floor height in metres (overrides the median rule).
        min_height: Heights below this are invalid (None).
        height_priority: Columns that decide ``height``, best first (default :data:`PRIORITY`).
        n_floors_priority: Floor-count columns, best first (default :data:`N_FLOORS_PRIORITY`).
        good_heights: Reliable height columns for the floor-height statistics.
        good_n_floors: Reliable floor-count columns for the floor-height statistics.
        priority: Deprecated alias of ``height_priority``.
        source_names: ``{column_or_prefix: source name}`` merged over :data:`SOURCE_NAMES`, for your own
            columns (default: any unknown prefix is ``user_survey``).

    Returns:
        GeoDataFrame copy with ``height``, ``heightSource``, ``heightColumn``, ``nFloors`` (nullable
        Int64), ``nFloorsSource``, ``nFloorsColumn``; ``attrs["floor_height"]``, ``attrs["floor_height_source"]`` ("user",
        "median" or "default"), ``attrs["floor_height_n"]`` (buildings used for the median) and
        ``attrs["height_priority"]`` / ``attrs["n_floors_priority"]`` (the lists used).
    """
    if priority is not None and height_priority is not None:
        raise ValueError("pass height_priority or priority, not both")
    custom = height_priority is not None or priority is not None or n_floors_priority is not None
    hp, nfp, counts = resolve_priorities(height_priority or priority, n_floors_priority)
    out = normalize_height_columns(gdf, columns=[*hp, *nfp, *[c for c in gdf.columns if _SOURCE_COLUMN.match(str(c))]])
    hp, nfp, counts = append_unlisted(list(out.columns), hp, nfp, counts)
    if custom:  # only the lists the user wrote: the defaults list many columns that are normally absent
        given = [*(hp if (height_priority or priority) is not None else []), *(nfp if n_floors_priority is not None else [])]
        missing = [c for c in dict.fromkeys(given) if c not in out.columns]
        if missing:
            warnings.warn(f"priority columns not found in the data (skipped): {missing}", UserWarning, stacklevel=2)
    cols = [c for c in hp if c in out.columns]

    def best(columns, convert=None):
        val = pd.Series(np.nan, index=out.index, dtype="float64")
        src = pd.Series(None, index=out.index, dtype="object")
        for c in columns:
            v = out[c].astype("float64")
            if c in counts:
                if convert is None:
                    continue
                v = v.where(v >= 1) * convert
            ok = val.isna() & (v >= min_height)
            val[ok] = v[ok]
            src[ok] = c
        return val, src

    # Floor height from reliable floor counts paired with reliable heights only.
    real = [c for c in (good_n_floors if good_n_floors is not None else REAL_FLOOR_COLUMNS) if c in out.columns]
    real_n = pd.Series(np.nan, index=out.index, dtype="float64")
    for c in real:
        real_n = real_n.fillna(out[c].where(out[c] >= 1))
    good = [c for c in (good_heights if good_heights is not None else GOOD_HEIGHT_COLUMNS) if c in out.columns and c not in counts]
    good_h, _ = best(good)
    ratio = (good_h / real_n).dropna()
    if floor_height is not None:
        fh, fh_src = float(floor_height), "user"
    elif len(ratio) >= MIN_FLOORS_FOR_MEDIAN:
        fh, fh_src = float(ratio.median()), "median"
    else:
        fh, fh_src = DEFAULT_FLOOR_HEIGHT, "default"

    height, hsrc = best(cols, convert=fh)
    out["height"] = height
    out["heightColumn"] = hsrc
    out["heightSource"] = hsrc.map(lambda c: source_of(c, source_names) if isinstance(c, str) else None)
    nf_src = pd.Series(None, index=out.index, dtype="object")
    nf = pd.Series(np.nan, index=out.index, dtype="float64")
    for c in (c for c in nfp if c in out.columns):
        ok = nf.isna() & (out[c] >= 1)
        nf[ok] = out[c][ok].round()
        nf_src[ok] = c
    derived = nf.isna() & height.notna()
    nf[derived] = np.maximum(1, (height[derived] / fh).round())
    nf_src[derived] = "height"
    out["nFloors"] = nf.astype("Int64")
    out["nFloorsColumn"] = nf_src
    out["nFloorsSource"] = nf_src.map(
        lambda c: c if c == "height" else source_of(c, source_names) if isinstance(c, str) else None
    )
    out.attrs["floor_height"] = fh
    out.attrs["floor_height_source"] = fh_src
    out.attrs["floor_height_n"] = int(len(ratio))
    out.attrs["height_priority"] = hp
    out.attrs["n_floors_priority"] = nfp
    return out
