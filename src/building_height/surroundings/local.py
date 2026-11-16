"""Local-terrain gradient around a building, with no external vector data.

Samples the DSM in a ring around each footprint (outward buffer
``ring_buffer``, with the footprint itself plus an inner ``exclude_buffer``
removed, and any other footprints subtracted so neighbouring buildings never
contaminate the sample) and fits a single plane through the ring's elevation
points (:func:`building_height._geometry.fit_plane_gradient`) to get the
local terrain's slope magnitude and compass bearing (direction of steepest
ascent, degrees clockwise from north).
"""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import pandas as pd

from .. import defaults
from .._geometry import bearing_from_vector, fit_plane_gradient
from .._raster import get_crs, resolve_nodata, sample_raster
from ._sample import window_to_metric_points


def from_local_terrain(
    dsm_path: str,
    footprints: gpd.GeoDataFrame,
    resolution: tuple[float, float] = defaults.DTM.RESOLUTION,
    ring_buffer: float = defaults.Surroundings.RING_BUFFER,
    exclude_buffer: float = defaults.Surroundings.EXCLUDE_BUFFER,
    outlier_sigma: float = defaults.Surroundings.OUTLIER_SIGMA,
    nodata: float | None = defaults.DTM.NODATA,
) -> pd.DataFrame:
    """Estimate terrain slope and bearing in a ring around each footprint.

    Args:
        dsm_path (str): Path to the DSM raster.
        footprints (gpd.GeoDataFrame): Building footprint polygons.
        resolution (tuple[float, float]): ``(x, y)`` sampling resolution in metres.
        ring_buffer (float): Outward distance (metres) sampled around each footprint.
        exclude_buffer (float): Extra margin (metres) beyond the footprint
            boundary excluded from the ring.
        outlier_sigma (float): Residual outlier-rejection threshold for the
            plane fit, see :func:`building_height._geometry.fit_plane_gradient`.
        nodata (float | None): Nodata sentinel in the DSM, or ``None`` to auto-resolve.

    Returns:
        pd.DataFrame: Indexed like ``footprints.index`` with columns
            ``gradient`` (dimensionless slope, elevation change per metre) and
            ``direction`` (bearing in degrees, clockwise from north, of steepest ascent).
    """
    nodata = resolve_nodata(dsm_path, nodata)
    dsm_crs = get_crs(dsm_path)
    gdf = gpd.GeoDataFrame({"_id": footprints.index}, geometry=footprints.geometry.values, crs=footprints.crs)
    gdf = gdf.to_crs(gdf.estimate_utm_crs())
    working_crs = gdf.crs

    footprint_union = gdf.geometry.buffer(exclude_buffer).union_all()
    ring = gdf.geometry.buffer(ring_buffer).difference(footprint_union)

    windows = sample_raster(dsm_path, gpd.GeoSeries(ring, crs=gdf.crs), resolution=resolution, crop=True, nodata=nodata)

    rows = []
    for building_id, window, geom in zip(gdf["_id"], windows, ring):
        if window is None or geom.is_empty:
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
