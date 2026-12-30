"""Final height and floor count of footprints from your own heights and the public sources, by priority.

Your own heights are a survey, a drone or LiDAR surface model, or Vantor files. The public ones come from
:func:`pygeofeatures.buildings.source_heights`. :func:`assign_heights` does every step.

**Column naming.** A source column is ``<source>_<quantity>``: ``height`` is metres, ``nFloors`` is a
count of floors. ``<source>`` says where the value comes from: ``survey_`` (field survey), ``cadaster_``
(cadaster), ``photo_`` (photogrammetry: drone or aerial photos, point clouds, lidar), ``vantor_``
(Vantor), ``overture_``, ``osm_``, ``gem15_``, ``gba_``, ``microsoft_`` and ``ghsl_`` (open datasets).

**Two priority lists**, best source first, both user-configurable:

- :data:`PRIORITY` (``height_priority``): which columns decide ``height``. The first valid value wins.
- :data:`N_FLOORS_PRIORITY` (``n_floors_priority``): which columns decide ``nFloors``.

A column listed in ``n_floors_priority`` is a **floor count**. If it also appears in ``height_priority`` it
takes part in the height ranking at that position, converted with ``nFloors * floor_height`` (that is how
``cadaster_nFloors`` ranks between ``photo_height`` and ``overture_height``). A column listed only in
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
from pygeofeatures.buildings import source_heights
from pygeofeatures.buildings.heights import MIN_BUILDINGS, mean_floor_height

PRIORITY: list[str] = [
    "survey_height",
    "survey_nFloors",
    "cadaster_height",
    "photo_height",
    "cadaster_nFloors",
    "overture_height",
    "osm_height",
    "overture_nFloors",
    "osm_nFloors",
    "vantor_height",
    "gem15_height",
    "gba_height",
    "microsoft_height",
    "ghsl_height",
]
"""Default ``height_priority``, best first. A survey of yours goes first, a drone height after the cadaster height. Entries that are also in :data:`N_FLOORS_PRIORITY` are floor counts."""

N_FLOORS_PRIORITY: list[str] = ["survey_nFloors", "cadaster_nFloors", "overture_nFloors", "osm_nFloors"]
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

MODELLED = ("gem15_height", "gba_height", "microsoft_height", "ghsl_height")
"""Heights that never take part in the metres per floor."""

SOURCE_NAMES: dict[str, str] = {
    "photo": "photo",
    "cadaster": "cadaster",
    "vantor": "vantor",
    "survey": "user_survey",
    "overture": "overture",
    "osm": "osm",
    "gem15": "gem15",
    "gba": "gba",
    "microsoft": "microsoft",
    "ghsl": "ghsl",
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


_SOURCE_COLUMN = re.compile(r"^(?!floor_|storey_|story_)[A-Za-z0-9]+_(height|nFloors)$")


def add_unlisted(columns: list[str], hp: list[str], nfp: list[str]) -> tuple[list[str], list[str], set[str]]:
    """Rank the ``*_height`` / ``*_nFloors`` columns found in the data but in neither list.

    A column of your own (its name is not in the default lists) goes first, with a warning. A default column that a custom list leaves out
    goes last. A ``_nFloors`` column is a count of floors.
    """
    known = {*hp, *nfp}
    extra = [c for c in columns if isinstance(c, str) and _SOURCE_COLUMN.match(c) and c not in known]
    own = [c for c in extra if c not in PRIORITY]
    left_out = [c for c in extra if c in PRIORITY]
    if own:
        warnings.warn(f"{own} not in height_priority / n_floors_priority: taken as your own data and ranked first. "
                      "Add them to the lists to choose their rank.", UserWarning, stacklevel=3)
    hp = [*own, *hp, *left_out]
    nfp = [*(c for c in own if c.endswith("_nFloors")), *nfp, *(c for c in left_out if c.endswith("_nFloors"))]
    return hp, nfp, set(nfp)


def _floor_ratio(table: pd.DataFrame, hp: list[str], counts: set[str], position: int, min_height: float) -> np.ndarray:
    """Height / floors per building from the sources that rank up to a place of the list, without the modelled ones."""
    before = hp[:position]
    heights = [c for c in before if c not in counts and c not in MODELLED]
    same_source = {c.removesuffix("_height") + "_nFloors" for c in heights}
    floors = [c for i, c in enumerate(hp) if c in counts and (i <= position or c in same_source)]
    height, count = (pd.Series(np.nan, index=table.index, dtype="float64") for _ in range(2))
    for c in heights:
        height = height.fillna(table[c].where(table[c] >= min_height))
    for c in floors:
        count = count.fillna(table[c].where(table[c] >= 1))
    return (height / count).to_numpy(float)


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


def add_source_heights(
    gdf: gpd.GeoDataFrame,
    sources: tuple[str, ...] = ("gem15", "gba", "microsoft"),
    cache_dir: str | Path = ".cache",
    min_height: float = 2.0,
    height_priority: list[str] | None = None,
    n_floors_priority: list[str] | None = None,
) -> gpd.GeoDataFrame:
    """Add ``gem15_height``, ``gba_height`` and ``microsoft_height`` for buildings lacking a better height.

    Only footprints with no valid value in any other column of the priority
    are looked up, with :func:`pygeofeatures.buildings.source_heights`. Downloads are cached in ``cache_dir``.
    GEM-15 solves the buildings that share a pixel together, so give all the buildings of the area.
    A failing source only emits a warning. Existing values are never overwritten.

    Args:
        gdf: Footprints (any CRS; EPSG:4326 assumed if none).
        sources: Subset of ``("gem15", "gba", "microsoft", "ghsl")``, in the order to query. ``"ghsl"`` is the average of a
            cell of about 100 m, so it is not in the default.
        cache_dir: Cache root.
        min_height: Minimum valid height in metres.
        height_priority: Columns that decide ``height``, best first (default :data:`PRIORITY`).
        n_floors_priority: Floor-count columns, best first (default :data:`N_FLOORS_PRIORITY`).

    Returns:
        GeoDataFrame copy with the requested ``*_height`` columns added/filled.
    """
    priority, n_floors, _ = resolve_priorities(height_priority, n_floors_priority)
    out = normalize_height_columns(gdf, columns=[*priority, *[c for c in gdf.columns if _SOURCE_COLUMN.match(str(c))]])
    priority, _, counts = add_unlisted(list(out.columns), priority, n_floors)
    if out.crs is None:
        out = out.set_crs("EPSG:4326")
    better = [c for c in priority if c in out.columns and c not in MODELLED]
    valid = pd.DataFrame({c: out[c] >= min_height if c not in counts else out[c] >= 1 for c in better})
    for name in sources:
        col = f"{name}_height"
        have_better = valid.any(axis=1) if better else pd.Series(False, index=out.index)
        if col in out.columns:
            have_better = have_better | (out[col] >= min_height)
        else:
            out[col] = np.nan
        todo = out.index[~have_better.to_numpy()]
        if len(todo) == 0:
            continue
        try:
            asked = out if name == "gem15" else out.loc[todo]
            vals = pd.Series(source_heights(asked, name, cache_dir), index=asked.index)
        except Exception as exc:  # noqa: BLE001 - one source must not kill the others
            warnings.warn(f"{name} height download failed: {exc}", stacklevel=2)
            continue
        out.loc[todo, col] = vals.loc[todo].to_numpy()
        out[col] = out[col].where(out[col] > 0)
    return out


def consolidate_heights(
    gdf: gpd.GeoDataFrame,
    floor_height: float | None = None,
    min_height: float = 2.0,
    height_priority: list[str] | None = None,
    n_floors_priority: list[str] | None = None,
    source_names: dict[str, str] | None = None,
) -> gpd.GeoDataFrame:
    """Build the final ``height`` and ``nFloors`` columns from ranked sources.

    ``height`` is taken per building from the best-ranked column of ``height_priority`` with a valid
    value (below ``min_height`` is invalid). A column that is also in ``n_floors_priority`` is a floor
    count and is converted: ``height = nFloors * floor_height``. ``heightSource`` is the NAME OF THE SOURCE
    of the winning column (``photo``, ``cadaster``, ``vantor``, ``user_survey``, ``overture``, ``osm``, ``gem15``,
    ``gba``, ``microsoft``; see :func:`source_of`) and ``heightColumn`` is that column. ``nFloors`` is the first valid
    count of ``n_floors_priority`` (``nFloorsSource`` = its source name, ``nFloorsColumn`` = the column),
    else ``round(height / floor_height)`` (at least 1) with ``nFloorsSource = nFloorsColumn = "height"``.

    **Your own columns.** A ``<prefix>_height`` / ``<prefix>_nFloors`` column that is in neither list (for example ``lidar_height``) is your
    own data. It goes first, a warning names it, and its source name is ``user_survey`` (or what ``source_names`` says). Put it in the
    list to choose its rank.

    **Metres per floor.** ``floor_height`` if given. Else, for each count of floors, the mean ``height / nFloors`` of the buildings that
    have both in a source of that rank or better, when they are more than 50. Else 3 m. Modelled heights (GEM-15, GBA, Microsoft) are not used.

    Args:
        gdf: Footprints with any of the priority columns.
        floor_height: Fixed floor height in metres (no statistics).
        min_height: Heights below this are invalid (None).
        height_priority: Columns that decide ``height``, best first (default :data:`PRIORITY`).
        n_floors_priority: Floor-count columns, best first (default :data:`N_FLOORS_PRIORITY`).
        source_names: ``{column_or_prefix: source name}`` merged over :data:`SOURCE_NAMES`, for your own
            columns (default: any unknown prefix is ``user_survey``).

    Returns:
        GeoDataFrame copy with ``height``, ``heightSource``, ``heightColumn``, ``nFloors`` (nullable
        Int64), ``nFloorsSource``, ``nFloorsColumn``. ``attrs["floor_height"]`` is the value of all the sources, which turns heights
        into floors, ``attrs["floor_height_source"]`` is "user", "mean" or "default", and ``attrs["floor_height_n"]`` the buildings behind
        it. ``attrs["floor_heights"]`` has the value used for each count column.
        ``attrs["height_priority"]`` / ``attrs["n_floors_priority"]`` (the lists used).
    """
    custom = height_priority is not None or n_floors_priority is not None
    hp, nfp, counts = resolve_priorities(height_priority, n_floors_priority)
    out = normalize_height_columns(gdf, columns=[*hp, *nfp, *[c for c in gdf.columns if _SOURCE_COLUMN.match(str(c))]])
    hp, nfp, counts = add_unlisted(list(out.columns), hp, nfp)
    if custom:  # only the lists the user wrote: the defaults list many columns that are normally absent
        given = [*(hp if height_priority is not None else []), *(nfp if n_floors_priority is not None else [])]
        missing = [c for c in dict.fromkeys(given) if c not in out.columns]
        if missing:
            warnings.warn(f"priority columns not found in the data (skipped): {missing}", UserWarning, stacklevel=2)
    cols = [c for c in hp if c in out.columns]

    def metres_per_floor(position: int) -> tuple[float, int]:
        ratio = _floor_ratio(out, cols, counts, position, min_height)
        value, n = mean_floor_height(ratio)
        return (value if floor_height is None else float(floor_height)), n

    fh, n = metres_per_floor(len(cols))
    fh_src = "user" if floor_height is not None else "mean" if n > MIN_BUILDINGS else "default"
    per_column = {c: metres_per_floor(i)[0] for i, c in enumerate(cols) if c in counts}

    height = pd.Series(np.nan, index=out.index, dtype="float64")
    hsrc = pd.Series(None, index=out.index, dtype="object")
    for c in cols:
        v = out[c].astype("float64")
        if c in counts:
            v = v.where(v >= 1) * per_column[c]
        ok = height.isna() & (v >= min_height)
        height[ok], hsrc[ok] = v[ok], c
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
    out.attrs["floor_height_n"] = n
    out.attrs["floor_heights"] = per_column
    out.attrs["height_priority"] = hp
    out.attrs["n_floors_priority"] = nfp
    return out


def measured_heights(gdf: gpd.GeoDataFrame, dsm: str | Path, folder: str | Path, ground_method: str = "cloth") -> gpd.GeoDataFrame:
    """``photo_height`` measured on a surface model of yours, where the footprints have none yet.

    Args:
        gdf: Footprints.
        dsm: Surface model (drone, aerial photos or LiDAR), a raster.
        folder: Folder of the working copy and the ground model.
        ground_method: One of :data:`building_height.pipeline.METHODS` or :data:`building_height.pipeline.FILTERS`.

    Returns:
        A copy with ``photo_height``.
    """
    from building_height.pipeline import drone_heights
    from building_height.preprocessing import prepare_dsm

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    surface = prepare_dsm(dsm, folder / "dsm.tif", overwrite=True)
    result = drone_heights(surface, gdf[[gdf.geometry.name]], folder, methods=(ground_method,), verbose=False)
    measured = result.heights[f"{ground_method}_height"]
    out = gdf.copy()
    out["photo_height"] = out["photo_height"].fillna(measured) if "photo_height" in out else measured
    return out


def assign_heights(
    gdf: gpd.GeoDataFrame,
    cache_dir: str | Path = ".cache",
    dsm: str | Path | None = None,
    ground_method: str = "cloth",
    sources: tuple[str, ...] = ("gem15", "gba", "microsoft"),
    floor_height: float | None = None,
    height_priority: list[str] | None = None,
    n_floors_priority: list[str] | None = None,
    source_names: dict[str, str] | None = None,
) -> gpd.GeoDataFrame:
    """Final height and floors of footprints: measure on your surface model, complete from public data, choose by priority.

    Args:
        gdf: Footprints, with any ``<source>_height`` and ``<source>_nFloors`` columns.
        cache_dir: Folder of the downloads and of the ground model.
        dsm: Surface model of yours. ``None`` = no measurement.
        ground_method: See :func:`measured_heights`.
        sources: Public sources asked for the buildings without a better height. ``()`` = none.
        floor_height: See :func:`consolidate_heights`.
        height_priority: See :func:`consolidate_heights`.
        n_floors_priority: See :func:`consolidate_heights`.
        source_names: See :func:`consolidate_heights`.

    Returns:
        The result of :func:`consolidate_heights`.
    """
    lists = {"height_priority": height_priority, "n_floors_priority": n_floors_priority}
    out = normalize_height_columns(gdf, columns=[*(height_priority or []), *(n_floors_priority or [])])
    if dsm is not None:
        out = measured_heights(out, dsm, Path(cache_dir) / "dsm", ground_method)
    if sources:
        out = add_source_heights(out, cache_dir=cache_dir, sources=tuple(sources), **lists)
    return consolidate_heights(out, floor_height=floor_height, source_names=source_names, **lists)
