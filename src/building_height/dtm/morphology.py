"""Morphological ground filters, PMF and SMRF.

Both remove objects with openings (erosion, then dilation) of growing size.
An object disappears when the window is wider than it. What drops more than
the terrain could between two windows is not ground.

- PMF, progressive morphological filter (Zhang et al., 2003).
- SMRF, simple morphological filter (Pingel et al., 2013). It then builds a
  provisional surface and keeps the pixels close to it, with more tolerance
  on slopes.

Square windows are used in both.
"""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import scipy.ndimage

from .. import defaults
from ._ground import dtm_from_ground, fill_gaps, load_scene


def _open(surface: np.ndarray, size: int) -> np.ndarray:
    """Morphological opening with a square window of ``size`` pixels."""
    low = scipy.ndimage.minimum_filter(surface, size=size, mode="nearest")
    return scipy.ndimage.maximum_filter(low, size=size, mode="nearest")


def pmf_ground(
    surface: np.ndarray, cell: float, max_window: float, slope: float, initial_threshold: float, max_threshold: float
) -> np.ndarray:
    """Ground pixels of a surface with the progressive morphological filter.

    Args:
        surface (np.ndarray): 2-D elevation without gaps.
        cell (float): Pixel size in metres.
        max_window (float): Largest window in metres.
        slope (float): Largest expected terrain slope.
        initial_threshold (float): Accepted height difference (metres) in the smallest window.
        max_threshold (float): Accepted height difference (metres) in the largest windows.

    Returns:
        np.ndarray: Boolean mask.
    """
    ground = np.ones(surface.shape, dtype=bool)
    current, previous, size = surface, 1, 3
    largest = max(3, int(round(max_window / cell)))
    while True:
        size = min(size, largest | 1)
        opened = _open(current, size)
        threshold = min(max_threshold, slope * (size - previous) * cell + initial_threshold)
        ground &= current - opened <= threshold
        if size >= largest:
            return ground
        current, previous, size = opened, size, 2 * size - 1


def smrf_ground(
    surface: np.ndarray, cell: float, max_window: float, slope: float, elevation_threshold: float, elevation_scalar: float
) -> np.ndarray:
    """Ground pixels of a surface with the simple morphological filter.

    Args:
        surface (np.ndarray): 2-D elevation without gaps.
        cell (float): Pixel size in metres.
        max_window (float): Largest window in metres.
        slope (float): Largest expected terrain slope.
        elevation_threshold (float): Accepted height (metres) above the provisional surface.
        elevation_scalar (float): Extra height accepted per unit of slope of that surface.

    Returns:
        np.ndarray: Boolean mask.
    """
    objects = np.zeros(surface.shape, dtype=bool)
    current = surface
    for radius in range(1, max(1, int(round(max_window / cell / 2))) + 1):
        opened = _open(current, 2 * radius + 1)
        objects |= current - opened > slope * radius * cell
        current = opened
    provisional = fill_gaps(surface, ~objects)
    steepness = np.hypot(*np.gradient(provisional, cell))
    return np.abs(surface - provisional) <= elevation_threshold + elevation_scalar * steepness


def from_pmf(
    dsm_path: str,
    resolution: tuple[float, float] = defaults.DTM.RESOLUTION,
    footprints: gpd.GeoSeries | None = None,
    buffer: float = defaults.DTMFilter.BUILDING_BUFFER,
    max_window: float = defaults.DTMMorphology.MAX_WINDOW,
    slope: float = defaults.DTMMorphology.SLOPE,
    initial_threshold: float = defaults.DTMMorphology.INITIAL_THRESHOLD,
    max_threshold: float = defaults.DTMMorphology.MAX_THRESHOLD,
    max_depression_depth: float | None = defaults.DTM.MAX_DEPRESSION_DEPTH,
    smooth: bool = defaults.DTMFilter.SMOOTH,
    smoothing_sigma: float = defaults.DTMFilter.SMOOTHING_SIGMA,
    nodata: float = defaults.DTM.NODATA,
    area_of_interest: gpd.GeoSeries | None = None,
) -> np.ndarray:
    """DTM with the progressive morphological filter.

    Args:
        dsm_path (str): Path to the DSM raster.
        resolution (tuple[float, float]): ``(x, y)`` output resolution in metres.
        footprints (gpd.GeoSeries | None): Building footprints. Their pixels are never ground.
        buffer (float): Distance (metres) added around every footprint.
        max_window (float): Largest window in metres, wider than the objects to remove.
        slope (float): Largest expected terrain slope (rise over run).
        initial_threshold (float): Accepted height difference (metres) in the smallest window.
        max_threshold (float): Accepted height difference (metres) in the largest windows.
        max_depression_depth (float | None): Closed depressions deeper than this (metres)
            are never ground. ``None`` disables the check.
        smooth (bool): Whether to Gaussian-smooth the DTM.
        smoothing_sigma (float): Gaussian sigma in metres.
        nodata (float): Nodata value of the DSM (auto-resolved if ``None``), also
            written to output pixels without data.
        area_of_interest (gpd.GeoSeries | None): Optional area restricting where the DTM is computed.

    Returns:
        np.ndarray: The DTM on the working grid.
    """
    scene = load_scene(dsm_path, resolution, footprints, buffer, max_depression_depth, nodata, area_of_interest)
    ground = pmf_ground(scene.surface, scene.cell, max_window, slope, initial_threshold, max_threshold)
    return dtm_from_ground(scene, ground, smooth, smoothing_sigma)


def from_smrf(
    dsm_path: str,
    resolution: tuple[float, float] = defaults.DTM.RESOLUTION,
    footprints: gpd.GeoSeries | None = None,
    buffer: float = defaults.DTMFilter.BUILDING_BUFFER,
    max_window: float = defaults.DTMMorphology.MAX_WINDOW,
    slope: float = defaults.DTMMorphology.SMRF_SLOPE,
    elevation_threshold: float = defaults.DTMMorphology.ELEVATION_THRESHOLD,
    elevation_scalar: float = defaults.DTMMorphology.ELEVATION_SCALAR,
    max_depression_depth: float | None = defaults.DTM.MAX_DEPRESSION_DEPTH,
    smooth: bool = defaults.DTMFilter.SMOOTH,
    smoothing_sigma: float = defaults.DTMFilter.SMOOTHING_SIGMA,
    nodata: float = defaults.DTM.NODATA,
    area_of_interest: gpd.GeoSeries | None = None,
) -> np.ndarray:
    """DTM with the simple morphological filter.

    Args:
        dsm_path (str): Path to the DSM raster.
        resolution (tuple[float, float]): ``(x, y)`` output resolution in metres.
        footprints (gpd.GeoSeries | None): Building footprints. Their pixels are never ground.
        buffer (float): Distance (metres) added around every footprint.
        max_window (float): Largest window in metres, wider than the objects to remove.
        slope (float): Slope (rise over run) that marks an object.
        elevation_threshold (float): Accepted height (metres) above the provisional surface.
        elevation_scalar (float): Extra height accepted per unit of slope of that surface.
        max_depression_depth (float | None): Closed depressions deeper than this (metres)
            are never ground. ``None`` disables the check.
        smooth (bool): Whether to Gaussian-smooth the DTM.
        smoothing_sigma (float): Gaussian sigma in metres.
        nodata (float): Nodata value of the DSM (auto-resolved if ``None``), also
            written to output pixels without data.
        area_of_interest (gpd.GeoSeries | None): Optional area restricting where the DTM is computed.

    Returns:
        np.ndarray: The DTM on the working grid.
    """
    scene = load_scene(dsm_path, resolution, footprints, buffer, max_depression_depth, nodata, area_of_interest)
    ground = smrf_ground(scene.surface, scene.cell, max_window, slope, elevation_threshold, elevation_scalar)
    return dtm_from_ground(scene, ground, smooth, smoothing_sigma)
