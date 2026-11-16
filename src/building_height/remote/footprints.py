"""Loads a user-supplied building footprint layer.

This package never fetches footprints itself: a real per-building
footprint layer (e.g. from OpenStreetMap, a cadastral dataset, or a
building-detection model) is always the caller's own input.
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd


def load_footprints(path: str | Path, id_column: str | None = None) -> gpd.GeoDataFrame:
    """Load a footprint layer with a stable string ``id`` column, in EPSG:4326.

    Args:
        path (str | Path): Path to the footprint layer.
        id_column (str | None): Column to use as ``id``; if ``None``, an
            existing ``id`` column or the row index is used.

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

    return gdf[["id", "geometry"]].copy()
