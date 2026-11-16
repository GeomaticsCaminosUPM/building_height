"""Street-terrain gradient around a building, from the OSM street network.

Finds the OSM streets within ``search_radius`` of each footprint, samples the
DSM in a buffer (``street_buffer``) around those streets (excluding building
footprints), and fits a single plane through the sampled elevation points
(:func:`building_height._geometry.fit_plane_gradient`) to get the street's
local slope magnitude and compass bearing (direction of steepest ascent,
degrees clockwise from north). Useful to characterize the grade of the
street(s) a building fronts onto, as opposed to
:func:`building_height.surroundings.from_local_terrain`'s generic surrounding
terrain (which needs no street data at all).
"""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import pandas as pd

from .. import defaults
from .._geometry import bearing_from_vector, exclude_buildings, fit_plane_gradient
from .._osm import download_streets
from .._raster import get_crs, raster_bounds, resolve_nodata, sample_raster
from ._sample import window_to_metric_points


def from_streets(
    dsm_path: str,
    footprints: gpd.GeoDataFrame,
    resolution: tuple[float, float] = defaults.DTM.RESOLUTION,
    search_radius: float = defaults.Surroundings.SEARCH_RADIUS,
    street_buffer: float = defaults.Surroundings.STREET_BUFFER,
    exclusion_buffer: float = defaults.Exclusion.BUILDING_BUFFER,
    outlier_sigma: float = defaults.Surroundings.OUTLIER_SIGMA,
    network_type: str = defaults.Surroundings.NETWORK_TYPE,
    nodata: float | None = defaults.DTM.NODATA,
    osm_extract_path: str | None = None,
) -> pd.DataFrame:
    """Estimate street slope and bearing near each footprint.

    Args:
        dsm_path (str): Path to the DSM raster.
        footprints (gpd.GeoDataFrame): Building footprint polygons.
        resolution (tuple[float, float]): ``(x, y)`` sampling resolution in metres.
        search_radius (float): Distance (metres) around each footprint within
            which streets are considered.
        street_buffer (float): Half-width (metres) of the DSM sampling strip
            around each nearby street.
        exclusion_buffer (float): Distance (metres) added around every
            footprint before excluding it from the sampled area.
        outlier_sigma (float): Residual outlier-rejection threshold for the
            plane fit, see :func:`building_height._geometry.fit_plane_gradient`.
        network_type (str): OSM street network type (default ``"drive"``).
        nodata (float | None): Nodata sentinel in the DSM, or ``None`` to auto-resolve.
        osm_extract_path (str | None): Path to reuse/write the raw OSM XML
            extract, see :func:`building_height._osm.download_osm_extract`.
            Defaults to a deterministically-named temp file.

    Returns:
        pd.DataFrame: Indexed like ``footprints.index`` with columns
            ``gradient`` (dimensionless slope) and ``direction`` (bearing in
            degrees, clockwise from north, of steepest ascent). Rows with no
            nearby street are ``NaN``.
    """
    nodata = resolve_nodata(dsm_path, nodata)
    dsm_crs = get_crs(dsm_path)
    gdf = gpd.GeoDataFrame({"_id": footprints.index}, geometry=footprints.geometry.values, crs=footprints.crs)
    gdf = gdf.to_crs(gdf.estimate_utm_crs())
    working_crs = gdf.crs

    streets = download_streets(
        raster_bounds(dsm_path, crs=dsm_crs).to_crs(gdf.crs).buffer(search_radius),
        network_type=network_type,
        osm_extract_path=osm_extract_path,
    )
    streets = streets.to_crs(gdf.crs)

    search_area = gdf.geometry.buffer(search_radius)
    strips = search_area.intersection(streets.union_all().buffer(street_buffer)) if len(streets) else gpd.GeoSeries([None] * len(gdf), crs=gdf.crs)
    strips = exclude_buildings(gpd.GeoSeries(strips, crs=gdf.crs), footprints.geometry, buffer=exclusion_buffer)

    windows = sample_raster(dsm_path, strips, resolution=resolution, crop=True, nodata=nodata)

    rows = []
    for building_id, window, geom in zip(gdf["_id"], windows, strips):
        if window is None or geom is None or geom.is_empty:
            rows.append({"_id": building_id, "gradient": np.nan, "direction": np.nan})
            continue
        x, y, z = window_to_metric_points(window, geom, dsm_crs, working_crs, nodata)
        dzdx, dzdy = fit_plane_gradient(x, y, z, outlier_sigma=outlier_sigma)
        rows.append({
            "_id": building_id,
            "gradient": float(np.hypot(dzdx, dzdy)),
            "direction": float(bearing_from_vector(dzdx, dzdy)),
        })

    return pd.DataFrame(rows).set_index("_id").rename_axis(footprints.index.name)
