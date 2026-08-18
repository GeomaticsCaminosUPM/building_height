"""Loads a user-supplied building footprint layer.

Same responsibility as building_year's footprints/loader.py: this
package never fetches footprints itself, a real per-building footprint
layer is always the caller's input, see the other city_risk_visor
sibling tools (build_lomas_centinela.py etc.) for how that gets built
in the first place.
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd


def load_footprints(path: str | Path, id_column: str | None = None) -> gpd.GeoDataFrame:
    """Loads a footprint layer and ensures it has a stable string `id`
    column, reprojecting to EPSG:4326 if it isn't already there."""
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
