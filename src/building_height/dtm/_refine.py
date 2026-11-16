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
    """Drop seeds whose local nearest-neighbour gradient is too steep (coarse then fine).

    Args:
        points (gpd.GeoDataFrame): Seed points with a ``height`` column.
        resolution (tuple[float, float]): ``(x, y)`` pixel size in metres.
        max_gradient (float): Maximum accepted slope.
        neighbor_search_radius (float): Maximum neighbour distance (metres).

    Returns:
        gpd.GeoDataFrame: The surviving points.
    """
    for k in (50, 10):
        points = points.copy()
        points["gradient"] = nearest_neighbor_gradient(points, value_column="height", k=k, min_distance=neighbor_search_radius)
        points = points.loc[points["gradient"].notna()]
        points = points.loc[points["gradient"].abs() < max_gradient * np.min(resolution)]
    return points


def _reject_by_surface_gradient(points: gpd.GeoDataFrame, dtm: np.ndarray, img_bounds: gpd.GeoSeries, max_gradient: float, nodata: float) -> tuple[gpd.GeoDataFrame, bool]:
    """Drop seeds lying on a steep patch of the interpolated surface.

    Args:
        points (gpd.GeoDataFrame): Seed points with a ``height`` column.
        dtm (np.ndarray): Interpolated surface (``NaN`` outside the data).
        img_bounds (gpd.GeoSeries): Raster extent and CRS.
        max_gradient (float): Maximum accepted surface gradient.
        nodata (float): Fill value for masked gradient pixels.

    Returns:
        tuple[gpd.GeoDataFrame, bool]: The kept points and whether any were dropped.
    """
    masked = np.ma.masked_where(np.isnan(dtm), dtm)
    surface_gradient = np.sqrt(np.gradient(masked, axis=0) ** 2 + np.gradient(masked, axis=1) ** 2).filled(nodata)

    xmin, ymin, xmax, ymax = img_bounds.total_bounds
    width_span, height_span = xmax - xmin, ymax - ymin
    px = points.to_crs(img_bounds.crs).geometry.x.to_numpy()
    py = points.to_crs(img_bounds.crs).geometry.y.to_numpy()
    # North-up grid (see tin_interpolate): row 0 is the northern edge.
    col = np.floor((px - xmin) / width_span * surface_gradient.shape[1]).astype(int)
    row = np.floor((ymax - py) / height_span * surface_gradient.shape[0]).astype(int)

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

    Args:
        dtm (np.ndarray): Raster with ``NaN`` gaps.
        resolution (tuple[float, float]): ``(x, y)`` pixel size in metres.
        smoothing_sigma (float): Gaussian sigma in metres.

    Returns:
        np.ndarray: The smoothed raster, ``NaN`` far from valid data.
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
        points (gpd.GeoDataFrame): Candidate ground points with a ``height`` column.
        img_bounds (gpd.GeoSeries): Output raster extent and CRS.
        resolution (tuple[float, float]): ``(x, y)`` output resolution in metres.
        max_gradient (float): Maximum accepted slope (elevation units per metre).
        nodata (float): Nodata sentinel used outside the interpolated area.
        smooth (bool): Whether to Gaussian-smooth the final DTM.
        smoothing_sigma (float): Gaussian smoothing sigma in metres.
        neighbor_search_radius (float): Maximum neighbour distance (metres) used
            to estimate each seed's local gradient; should be a few times the
            typical seed spacing.

    Returns:
        tuple[np.ndarray, gpd.GeoDataFrame]: The DTM raster and the seed points
            used for the final interpolation.

    Raises:
        ValueError: If fewer than 3 seeds survive gradient filtering.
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
