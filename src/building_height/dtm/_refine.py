"""Gradient-based seed rejection and TIN interpolation shared by both DTM methods.

Once either DTM method (streets or statistics) has produced a set of
candidate ground seed points, :func:`refine_and_interpolate` runs the common
back end:

1. Reject seeds with an implausibly steep *local* gradient among their
   neighbours (:func:`building_height._geometry.nearest_neighbor_gradient`),
   applied twice -- first with a coarse neighbourhood (``k=50``) to catch
   points sitting near a large discontinuity, then with a fine one (``k=10``)
   to catch small-scale noise -- since a genuine ground sample should look
   locally consistent with its surroundings at both scales.
2. Interpolate the survivors into a continuous raster via Delaunay/TIN
   interpolation (:func:`building_height._geometry.tin_interpolate`).
3. Reject any seed sitting in a patch of the *interpolated surface itself*
   that is implausibly steep (a symptom of a bad/sparse seed nearby) and
   re-interpolate once more if any were dropped.
4. Optionally Gaussian-smooth the result.
"""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import scipy.ndimage

from .._geometry import nearest_neighbor_gradient, tin_interpolate


def _reject_by_neighbor_gradient(points: gpd.GeoDataFrame, resolution: tuple[float, float], max_gradient: float, neighbor_search_radius: float) -> gpd.GeoDataFrame:
    for k in (50, 10):
        points = points.copy()
        points["gradient"] = nearest_neighbor_gradient(points, value_column="height", k=k, min_distance=neighbor_search_radius)
        points = points.loc[points["gradient"].notna()]
        points = points.loc[points["gradient"].abs() < max_gradient * np.min(resolution)]
    return points


def _reject_by_surface_gradient(points: gpd.GeoDataFrame, dtm: np.ndarray, img_bounds: gpd.GeoSeries, max_gradient: float, nodata: float) -> tuple[gpd.GeoDataFrame, bool]:
    masked = np.ma.masked_where(np.isnan(dtm), dtm)
    surface_gradient = np.sqrt(np.gradient(masked, axis=0) ** 2 + np.gradient(masked, axis=1) ** 2).filled(nodata)

    xmin, ymin, xmax, ymax = img_bounds.total_bounds
    width_span, height_span = xmax - xmin, ymax - ymin
    px = points.to_crs(img_bounds.crs).geometry.x.to_numpy()
    py = points.to_crs(img_bounds.crs).geometry.y.to_numpy()
    col = np.round((px - xmin) / width_span * (surface_gradient.shape[1] - 1)).astype(int)
    row = np.round((py - ymin) / height_span * (surface_gradient.shape[0] - 1)).astype(int)

    point_gradient = np.zeros(len(points))
    for di in (-1, 0, 1):
        for dj in (-1, 0, 1):
            r = np.clip(row + dj, 0, surface_gradient.shape[0] - 1)
            c = np.clip(col + di, 0, surface_gradient.shape[1] - 1)
            point_gradient = np.maximum(point_gradient, surface_gradient[r, c])

    keep = (point_gradient >= 0) & (point_gradient < max_gradient)
    return points.loc[keep], bool(keep.sum() < len(points))


def _smooth_preserving_nodata(dtm: np.ndarray, resolution: tuple[float, float], smoothing_sigma: float) -> np.ndarray:
    """NaN-safe Gaussian smoothing via normalized convolution.

    ``scipy.ndimage.gaussian_filter`` treats ``NaN`` like any other float and
    lets it contaminate every neighbouring pixel it touches -- with the large
    sigma used here (metres, converted to pixels via ``resolution``) that
    would spread the "outside the interpolated area" gaps into most of the
    raster. Instead, NaNs are filled with 0, smoothed, and divided by the
    smoothed indicator of "was this pixel valid" (normalized/"NaN-aware"
    convolution): pixels far from any valid data (smoothed weight ~0) are
    restored to ``NaN`` rather than divided by ~0.
    """
    sigma_px = (smoothing_sigma / resolution[1], smoothing_sigma / resolution[0])
    valid = ~np.isnan(dtm)
    if not valid.any():
        return dtm

    filled = np.where(valid, dtm, 0.0)
    smoothed = scipy.ndimage.gaussian_filter(filled, sigma=sigma_px)
    weights = scipy.ndimage.gaussian_filter(valid.astype(np.float64), sigma=sigma_px)

    with np.errstate(invalid="ignore", divide="ignore"):
        result = smoothed / weights
    result[weights < 1e-6] = np.nan
    return result


def refine_and_interpolate(
    points: gpd.GeoDataFrame,
    img_bounds: gpd.GeoSeries,
    resolution: tuple[float, float],
    max_gradient: float,
    nodata: float,
    smooth: bool,
    smoothing_sigma: float,
    neighbor_search_radius: float,
) -> tuple[np.ndarray, gpd.GeoDataFrame]:
    """Reject unreliable ground seeds and interpolate the rest into a DTM raster.

    Args:
        points: Candidate ground points with a ``height`` column.
        img_bounds: Output raster extent and CRS.
        resolution: ``(x, y)`` output resolution in metres.
        max_gradient: Maximum accepted slope (elevation units per metre).
        nodata: Nodata sentinel used to fill the output outside the interpolated area.
        smooth: Whether to Gaussian-smooth the final DTM.
        smoothing_sigma: Gaussian smoothing sigma/radius in metres.
        neighbor_search_radius: Maximum neighbour distance (metres) considered
            when estimating each seed's local gradient; should be a few times
            the typical spacing between seed points, or every point risks
            having no neighbour within range and being dropped.

    Returns:
        ``(dtm, points)``: the 2-D ``numpy.ndarray`` DTM raster, and the
        ground seed points (with ``height`` column) that survived filtering
        and were actually used for the final interpolation.
    """
    points = _reject_by_neighbor_gradient(points, resolution, max_gradient, neighbor_search_radius)
    if len(points) < 3:
        raise ValueError("Not enough reliable ground samples survived gradient filtering to build a DTM.")

    dtm = tin_interpolate(points, bounds=img_bounds, resolution=resolution, value_column="height")

    refined, dropped_any = _reject_by_surface_gradient(points, dtm, img_bounds, max_gradient, nodata)
    if dropped_any and len(refined) >= 3:
        dtm = tin_interpolate(refined, bounds=img_bounds, resolution=resolution, value_column="height")
        points = refined

    if smooth:
        dtm = _smooth_preserving_nodata(dtm, resolution, smoothing_sigma)

    dtm[np.isnan(dtm)] = nodata
    return dtm, points
