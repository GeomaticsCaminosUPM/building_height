"""Loads a building footprint layer, or downloads one for an AOI.

A user-supplied layer is always preferred. Only when none is given are
footprints downloaded with :func:`pygeofeatures.buildings.load_footprints`
(best source first, gaps filled by the others).
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd


def load_footprints(path: str | Path, id_column: str | None = None, keep_columns: bool = False) -> gpd.GeoDataFrame:
    """Load a footprint layer with a stable string ``id`` column, in EPSG:4326.

    Args:
        path (str | Path): Path to the footprint layer.
        id_column (str | None): Column to use as ``id``; if ``None``, an
            existing ``id`` column or the row index is used.
        keep_columns (bool): Keep all attribute columns (e.g. ``photo_height``)
            instead of only ``id`` and ``geometry``.

    Returns:
        gpd.GeoDataFrame: Footprints with ``id`` and ``geometry`` columns.

    Raises:
        ValueError: If the layer has no CRS or has duplicate ids.
    """
    gdf = gpd.read_file(path)
    if gdf.crs is None:
        raise ValueError(f"{path} has no CRS set, refusing to guess one")
    gdf = gdf.to_crs("EPSG:4326")

    if id_column is not None:
        gdf = gdf.rename(columns={id_column: "id"})
    if "id" not in gdf.columns:
        gdf = gdf.reset_index(drop=True)
        gdf["id"] = gdf.index.astype(str)
    gdf["id"] = gdf["id"].astype(str)

    if gdf["id"].duplicated().any():
        raise ValueError(f"{path} has duplicate ids after loading, pass id_column explicitly")

    return gdf.copy() if keep_columns else gdf[["id", "geometry"]].copy()


def get_footprints(
    footprints: str | Path | gpd.GeoDataFrame | None = None,
    aoi=None,
    cache_dir: str | Path | None = None,
    sources: str | list[str] | None = None,
    keep_columns: bool = False,
) -> gpd.GeoDataFrame:
    """Return footprints with ``id`` + ``geometry`` in EPSG:4326, downloading if needed.

    Args:
        footprints: Path or GeoDataFrame supplied by the user. ``None`` means download.
        aoi: Area of interest used for the download (shapely geometry in
            EPSG:4326, GeoDataFrame, bbox ``(minx, miny, maxx, maxy)`` or file path).
        cache_dir: Cache directory for the downloaders.
        sources: Keys of ``pygeofeatures.buildings.SOURCES`` in priority order
            (default: all, best first).
        keep_columns: Keep extra columns of user-supplied footprints (height columns).

    Returns:
        gpd.GeoDataFrame: Footprints with ``id`` and ``geometry``.

    Raises:
        ValueError: If neither ``footprints`` nor ``aoi`` is given.
    """
    if footprints is None:
        if aoi is None:
            raise ValueError("Provide footprints or an aoi to download them for")
        from pygeofeatures import buildings
        from pygeofeatures.osm.areas import as_area

        area = as_area(gpd.read_file(aoi) if isinstance(aoi, (str, Path)) else aoi)
        keys = [sources] if isinstance(sources, str) else sources
        gdf = buildings.load_footprints(area, sources=keys, cache_dir=cache_dir)
        gdf = gdf.rename(columns={"building_id": "id"})
        return gdf[["id", "geometry"]].reset_index(drop=True)
    if isinstance(footprints, gpd.GeoDataFrame):
        gdf = footprints.to_crs("EPSG:4326") if footprints.crs is not None else footprints
        gdf = gdf.copy()
        if "id" not in gdf.columns:
            gdf["id"] = gdf.reset_index(drop=True).index.astype(str)
        gdf["id"] = gdf["id"].astype(str)
        return gdf if keep_columns else gdf[["id", "geometry"]]
    return load_footprints(footprints, keep_columns=keep_columns)
