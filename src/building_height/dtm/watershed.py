"""Watershed ground filter (Krauß, 2025).

1. Every pixel climbs to the top above it. Pixels that reach the same top
   form a segment, usually one object and the ground around it.
2. In the height histogram of a segment, the values below the first minimum are ground.
3. Large ground areas are kept. Small ones, which may be lower roofs, are
   kept only when they are as low as the large ones around them.
4. Ground grows to the neighbouring pixels while the slope is small.
"""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import pandas as pd
import scipy.ndimage
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from .. import defaults
from ._ground import dtm_from_ground, load_scene
from .statistics import _fill_nearest, _upsample, moving_window_percentile

# Heights above the lowest point of a segment are counted up to here, in metres.
_HISTOGRAM_TOP = 60.0


def climb_segments(surface: np.ndarray) -> np.ndarray:
    """Label every pixel with the top it reaches by steepest climb.

    Args:
        surface (np.ndarray): 2-D elevation without gaps.

    Returns:
        np.ndarray: Integer labels from 0.
    """
    rows, cols = surface.shape
    index = np.arange(rows * cols).reshape(rows, cols)
    padded, padded_index = np.pad(surface, 1, constant_values=-np.inf), np.pad(index, 1)
    best, target = surface.copy(), index.copy()
    for dr in (0, 1, 2):
        for dc in (0, 1, 2):
            window = (slice(dr, dr + rows), slice(dc, dc + cols))
            higher = padded[window] > best
            best = np.where(higher, padded[window], best)
            target = np.where(higher, padded_index[window], target)
    target = target.ravel()
    while True:
        further = target[target]
        if np.array_equal(further, target):
            return np.unique(target, return_inverse=True)[1].reshape(rows, cols)
        target = further


def low_part_of_segments(
    surface: np.ndarray, usable: np.ndarray, segments: np.ndarray, bin_width: float, histogram_sigma: float
) -> np.ndarray:
    """Pixels below the first minimum of the height histogram of their segment.

    Args:
        surface (np.ndarray): 2-D elevation.
        usable (np.ndarray): Pixels that count.
        segments (np.ndarray): Labels of :func:`climb_segments`.
        bin_width (float): Histogram bin in metres.
        histogram_sigma (float): Gaussian sigma of the histogram in metres.

    Returns:
        np.ndarray: Boolean mask. Segments without a minimum have none.
    """
    label, height = segments[usable], surface[usable]
    count = int(segments.max()) + 1
    base = np.full(count, np.inf)
    np.minimum.at(base, label, height)
    margin = 2
    level = np.minimum((height - base[label]) / bin_width, _HISTOGRAM_TOP / bin_width).astype(int) + margin
    width = int(level.max()) + 1 + margin
    histogram = np.bincount(label * width + level, minlength=count * width).reshape(count, width).astype(float)
    histogram = scipy.ndimage.gaussian_filter1d(histogram, histogram_sigma / bin_width, axis=1, mode="constant")
    step = np.diff(histogram, axis=1)
    rises_again = np.maximum.accumulate(step < -1e-6, axis=1) & (step > 1e-6)
    threshold = np.where(rises_again.any(axis=1), rises_again.argmax(axis=1), 0)
    low = np.zeros(surface.shape, dtype=bool)
    low[usable] = level <= threshold[label]
    return low


def _keep_reliable(low: np.ndarray, surface: np.ndarray, cell: float, min_size: float, agreement: float) -> np.ndarray:
    """Large ground areas, and the small ones that are as low as those around them."""
    labels, count = scipy.ndimage.label(low)
    if count == 0:
        return low
    extents = np.array([[s.stop - s.start for s in box] for box in scipy.ndimage.find_objects(labels)]) * cell
    large = ~((extents < min_size).all(axis=1) | (extents < min_size / 5).any(axis=1))
    if not large.any():
        large[np.bincount(labels.ravel())[1:].argmax()] = True
    sure = np.concatenate(([False], large))[labels]
    high, step = moving_window_percentile(
        surface, sure, (cell, cell), window_size=min_size, grid_spacing=min_size / 20, percentile=90,
        bin_width=0.25, min_valid_fraction=0.0,
    )
    around = _upsample(_fill_nearest(high), step, surface.shape)
    margin = pd.Series((surface - around)[low]).groupby(labels[low]).quantile(0.1)
    fits = np.zeros(count + 1, dtype=bool)
    fits[margin.index[margin <= agreement]] = True
    return sure | (low & fits[labels])


def _grow(ground: np.ndarray, usable: np.ndarray, surface: np.ndarray, max_step: float) -> np.ndarray:
    """Add the pixels joined to the ground by steps of at most ``max_step`` metres."""
    index = np.arange(surface.size).reshape(surface.shape)
    starts, ends = [], []
    for a, b in ((np.s_[:, :-1], np.s_[:, 1:]), (np.s_[:-1, :], np.s_[1:, :])):
        joined = usable[a] & usable[b] & (np.abs(surface[a] - surface[b]) <= max_step)
        starts.append(index[a][joined])
        ends.append(index[b][joined])
    start, end = np.concatenate(starts), np.concatenate(ends)
    graph = coo_matrix((np.ones(len(start), dtype=bool), (start, end)), shape=(surface.size, surface.size))
    count, labels = connected_components(graph, directed=False)
    reached = np.zeros(count, dtype=bool)
    reached[labels[ground.ravel()]] = True
    return (reached[labels].reshape(surface.shape) & usable) | ground


def watershed_ground(
    surface: np.ndarray, usable: np.ndarray, cell: float, presmoothing: float, bin_width: float,
    histogram_sigma: float, min_ground_size: float, agreement: float, growth_slope: float,
) -> np.ndarray:
    """Ground pixels of a surface with the watershed filter.

    Args:
        surface (np.ndarray): 2-D elevation without gaps.
        usable (np.ndarray): Pixels that may be ground.
        cell (float): Pixel size in metres.
        presmoothing (float): Gaussian sigma (metres) before the segmentation.
        bin_width (float): Histogram bin in metres.
        histogram_sigma (float): Gaussian sigma of the histogram in metres.
        min_ground_size (float): Size (metres) of the ground areas kept without a check.
        agreement (float): Height tolerance (metres) of the check of the others.
        growth_slope (float): Slope up to which ground grows.

    Returns:
        np.ndarray: Boolean mask.
    """
    segments = climb_segments(scipy.ndimage.gaussian_filter(surface, presmoothing / cell))
    low = low_part_of_segments(surface, usable, segments, bin_width, histogram_sigma)
    if not low.any():  # no segment has a second level above its lowest one
        return usable.copy()
    ground = _keep_reliable(low, surface, cell, min_ground_size, agreement)
    return _grow(ground, usable, surface, growth_slope * cell)


def from_watershed(
    dsm_path: str,
    resolution: tuple[float, float] = defaults.DTM.RESOLUTION,
    footprints: gpd.GeoSeries | None = None,
    buffer: float = defaults.DTMFilter.BUILDING_BUFFER,
    presmoothing: float = defaults.DTMWatershed.PRESMOOTHING,
    bin_width: float = defaults.DTMWatershed.BIN_WIDTH,
    histogram_sigma: float = defaults.DTMWatershed.HISTOGRAM_SIGMA,
    min_ground_size: float = defaults.DTMWatershed.MIN_GROUND_SIZE,
    agreement: float = defaults.DTMWatershed.AGREEMENT,
    growth_slope: float = defaults.DTMWatershed.GROWTH_SLOPE,
    max_depression_depth: float | None = defaults.DTM.MAX_DEPRESSION_DEPTH,
    smooth: bool = defaults.DTMFilter.SMOOTH,
    smoothing_sigma: float = defaults.DTMFilter.SMOOTHING_SIGMA,
    nodata: float = defaults.DTM.NODATA,
    area_of_interest: gpd.GeoSeries | None = None,
) -> np.ndarray:
    """DTM with the watershed ground filter.

    Args:
        dsm_path (str): Path to the DSM raster.
        resolution (tuple[float, float]): ``(x, y)`` output resolution in metres.
        footprints (gpd.GeoSeries | None): Building footprints. Their pixels are never ground.
        buffer (float): Distance (metres) added around every footprint.
        presmoothing (float): Gaussian sigma (metres) before the segmentation.
        bin_width (float): Bin (metres) of the height histogram of a segment.
        histogram_sigma (float): Gaussian sigma of that histogram in metres.
        min_ground_size (float): Size (metres) of the ground areas kept without a check.
        agreement (float): Height tolerance (metres) of the check of the others.
        growth_slope (float): Slope (rise over run) up to which ground grows.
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
    ground = watershed_ground(
        scene.surface, scene.usable, scene.cell, presmoothing, bin_width, histogram_sigma, min_ground_size,
        agreement, growth_slope,
    )
    return dtm_from_ground(scene, ground, smooth, smoothing_sigma)
