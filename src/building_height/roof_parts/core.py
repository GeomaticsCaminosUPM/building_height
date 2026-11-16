"""Orchestrates roof-part segmentation across a set of building footprints.

See :mod:`building_height.roof_parts` for the full methodology.
"""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import pandas as pd

from .. import defaults
from .._raster import get_crs, iter_windows, resolve_nodata
from ._segment import segment_roof
from ._vectorize import vectorize_parts

_EMPTY_COLUMNS = ["building_id", "geometry", "height", "gradient", "direction"]


def _eroded_sample_geometry(footprints: gpd.GeoDataFrame, dsm_crs, edge_buffer: float) -> gpd.GeoDataFrame:
    """Erode footprints by `edge_buffer` metres (always in UTM), then hand them back in the DSM's own CRS.

    The erosion distance is a physical metre quantity, so it must happen in a
    projected CRS regardless of the DSM's own CRS (which may be geographic).
    The sampled/vectorized geometry is then reprojected to the DSM's native
    CRS so that it stays consistent with the pixel grid `sample_raster` and
    `rasterio.transform.from_bounds` operate on.

    Args:
        footprints (gpd.GeoDataFrame): Building footprint polygons.
        dsm_crs (Any): CRS of the DSM raster.
        edge_buffer (float): Inward erosion distance in metres.

    Returns:
        gpd.GeoDataFrame: Footprints with ``building_id`` and a
            ``sample_geometry`` column in ``dsm_crs``.
    """
    gdf = gpd.GeoDataFrame({"building_id": footprints.index}, geometry=footprints.geometry.values, crs=footprints.crs)
    utm = gdf.to_crs(gdf.estimate_utm_crs())
    eroded = utm.geometry.buffer(-edge_buffer)
    sample_geometry = gpd.GeoSeries(np.where(eroded.is_empty, utm.geometry, eroded), crs=utm.crs)
    gdf["sample_geometry"] = sample_geometry.to_crs(dsm_crs)
    return gdf


def roof_parts(
    dsm_path: str,
    footprints: gpd.GeoDataFrame,
    resolution: tuple[float, float] = defaults.DTM.RESOLUTION,
    edge_buffer: float = defaults.RoofParts.EDGE_BUFFER,
    gradient_threshold_k: float = defaults.RoofParts.GRADIENT_THRESHOLD_K,
    min_gradient_threshold: float = defaults.RoofParts.MIN_GRADIENT_THRESHOLD,
    min_area_fraction: float = defaults.RoofParts.MIN_AREA_FRACTION,
    simplify_tolerance: float | None = None,
    nodata: float = defaults.DTM.NODATA,
) -> gpd.GeoDataFrame:
    """Segment every footprint's roof into structurally distinct, regularized parts.

    Args:
        dsm_path (str): Path to the DSM raster.
        footprints (gpd.GeoDataFrame): Building footprint polygons; parts
            reference rows by ``building_id`` (``footprints.index``).
        resolution (tuple[float, float]): ``(x, y)`` sampling resolution in metres.
        edge_buffer (float): Inward buffer (metres) applied to each footprint
            before sampling, to discard boundary-mixed pixels.
        gradient_threshold_k (float): Robust (MAD-based) standard deviations
            above the roof's median gradient magnitude a pixel must exceed to
            be a part boundary.
        min_gradient_threshold (float): Absolute floor (elevation units per
            metre) for the discontinuity threshold.
        min_area_fraction (float): Minimum part size, as a fraction of the
            footprint's valid pixels, below which a part is merged into its
            nearest larger neighbour.
        simplify_tolerance (float | None): Douglas-Peucker tolerance used before
            orthogonal regularization. Defaults to ``max(resolution)``.
        nodata (float): Nodata sentinel in the DSM.

    Returns:
        gpd.GeoDataFrame: Parts in a projected (UTM) CRS, with columns ``building_id`` (matching
            ``footprints.index``), ``geometry`` (part polygon), ``height``
            (median part elevation), ``gradient`` (mean gradient magnitude within
            the part) and ``direction`` (magnitude-weighted circular mean
            gradient bearing, in degrees clockwise from north, i.e. the downslope
            aspect of the part).
    """
    if simplify_tolerance is None:
        simplify_tolerance = max(resolution)

    nodata = resolve_nodata(dsm_path, nodata)
    src_crs = get_crs(dsm_path)
    utm_crs = footprints.estimate_utm_crs()
    gdf = _eroded_sample_geometry(footprints, src_crs, edge_buffer)

    # Streamed one building at a time (via `iter_windows`) rather than
    # collecting every building's raw pixel window into memory up front --
    # important for city-scale footprint datasets.
    windows = iter_windows(dsm_path, gdf["sample_geometry"], resolution=resolution, crop=True, nodata=nodata)

    records: list[dict] = []
    for building_id, window, footprint_geom in zip(gdf["building_id"], windows, gdf["sample_geometry"]):
        if window is None or footprint_geom.is_empty:
            continue
        elevation = window[0, :, :].astype(np.float64)
        del window
        invalid = (elevation == nodata) | np.isnan(elevation)
        if invalid.all():
            continue

        labels, magnitude, bearing_deg = segment_roof(
            elevation, invalid, resolution, gradient_threshold_k, min_gradient_threshold, min_area_fraction
        )
        records.extend(
            vectorize_parts(building_id, labels, elevation, magnitude, bearing_deg, invalid, footprint_geom.bounds, simplify_tolerance)
        )

    if not records:
        return gpd.GeoDataFrame(columns=_EMPTY_COLUMNS, geometry="geometry", crs=utm_crs)

    result = gpd.GeoDataFrame(pd.DataFrame(records), geometry="geometry", crs=src_crs)
    return result.to_crs(utm_crs)
