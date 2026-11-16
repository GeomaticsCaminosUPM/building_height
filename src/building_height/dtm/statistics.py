"""DTM method 2: low percentile of the DSM in a moving window around every pixel.

Ground = the ``percentile`` (default 5th) of the valid DSM pixels in a
``window_size`` (default 200 m) square centred on each pixel. Pixels near
footprints (``buffer``) and in deep closed depressions
(:mod:`building_height.dtm._depressions`) are excluded first.

Implementation: elevations are binned (``bin_width``) and the windowed
histogram is accumulated with box filters, giving the exact percentile (to
``bin_width``) every ``grid_spacing`` metres, then bilinearly interpolated
to every pixel. ``detrend_iterations`` repeats the computation on
``DSM - smoothed previous DTM`` to remove the downhill bias of a low
percentile on slopes.
"""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import scipy.ndimage

from .. import defaults
from .._raster import projected_bounds, read_on_grid, resolve_nodata
from ._building_mask import rasterize_building_mask
from ._depressions import deep_depressions
from ._refine import _smooth_preserving_nodata


def _cell_counts(values_bin: np.ndarray, cell_index: np.ndarray, n_bins: int, n_cells: int) -> tuple[np.ndarray, np.ndarray]:
    """Sort pixels by elevation bin once, so each bin's per-cell histogram is a cheap bincount.

    Args:
        values_bin (np.ndarray): Bin index of each pixel.
        cell_index (np.ndarray): Coarse-cell index of each pixel.
        n_bins (int): Number of elevation bins.
        n_cells (int): Number of coarse cells.

    Returns:
        tuple[np.ndarray, np.ndarray]: Cell indices sorted by bin, and the
            start offset of each bin in that array.
    """
    order = np.argsort(values_bin, kind="stable")
    sorted_bins = values_bin[order]
    sorted_cells = cell_index[order]
    boundaries = np.searchsorted(sorted_bins, np.arange(n_bins + 1))
    return sorted_cells, boundaries


def moving_window_percentile(
    values: np.ndarray,
    valid: np.ndarray,
    resolution: tuple[float, float],
    window_size: float,
    grid_spacing: float,
    percentile: float,
    bin_width: float,
    min_valid_fraction: float,
    value_range: tuple[float, float] | None = None,
) -> tuple[np.ndarray, int]:
    """Exact (to ``bin_width``) moving-window percentile, evaluated every ``grid_spacing``.

    Args:
        values (np.ndarray): 2-D elevation (or residual) array on the working grid.
        valid (np.ndarray): Boolean mask of pixels allowed to contribute.
        resolution (tuple[float, float]): ``(x, y)`` pixel size of ``values`` in metres.
        window_size (float): Side (metres) of the square window around each centre.
        grid_spacing (float): Spacing (metres) between window centres.
        percentile (float): Percentile (0-100).
        bin_width (float): Elevation bin width (metres).
        min_valid_fraction (float): Minimum fraction of valid pixels in a window.
        value_range (tuple[float, float] | None): Optional ``(low, high)`` clip
            range; values outside go to the first/last bin.

    Returns:
        tuple[np.ndarray, int]: ``(coarse, k)``, the percentile per cell of shape
            ``(ceil(rows / k), ceil(cols / k))`` (``NaN`` where too few valid
            pixels) and the cell size ``k`` in pixels.
    """
    k = max(1, int(round(grid_spacing / min(resolution))))
    rows, cols = values.shape
    crows, ccols = -(-rows // k), -(-cols // k)
    window_cells = max(1, int(round(window_size / (k * min(resolution)))))
    if window_cells % 2 == 0:
        window_cells += 1

    rr, cc = np.nonzero(valid)
    v = values[rr, cc]
    if value_range is None:
        low, high = float(v.min()), float(v.max())
    else:
        low, high = value_range
    n_bins = max(1, int(np.ceil((high - low) / bin_width)) + 1)
    v_bin = np.clip(((v - low) / bin_width).astype(np.int64), 0, n_bins - 1)
    cell_index = (rr // k) * ccols + (cc // k)
    n_cells = crows * ccols

    def window_sum(per_cell: np.ndarray) -> np.ndarray:
        """Sum of ``per_cell`` over the window around every cell.

        Args:
            per_cell (np.ndarray): Flat per-cell values.

        Returns:
            np.ndarray: ``(crows, ccols)`` window sums.
        """
        grid = per_cell.reshape(crows, ccols)
        return scipy.ndimage.uniform_filter(grid, size=window_cells, mode="constant", cval=0.0) * window_cells**2

    total = window_sum(np.bincount(cell_index, minlength=n_cells).astype(np.float64))
    window_pixels = (window_cells * k) ** 2
    target = total * (percentile / 100.0)
    enough = total >= max(1.0, min_valid_fraction * window_pixels)

    sorted_cells, boundaries = _cell_counts(v_bin, cell_index, n_bins, n_cells)
    result = np.full((crows, ccols), np.nan)
    cumulative = np.zeros((crows, ccols))
    pending = enough.copy()
    for b in range(n_bins):
        start, stop = boundaries[b], boundaries[b + 1]
        if stop == start:
            continue
        in_bin = window_sum(np.bincount(sorted_cells[start:stop], minlength=n_cells).astype(np.float64))
        new_cumulative = cumulative + in_bin
        reached = pending & (new_cumulative >= target - 1e-9)
        if reached.any():
            with np.errstate(invalid="ignore", divide="ignore"):
                fraction = np.where(in_bin > 0, (target - cumulative) / in_bin, 0.5)
            result[reached] = low + (b + np.clip(fraction[reached], 0.0, 1.0)) * bin_width
            pending &= ~reached
            if not pending.any():
                break
        cumulative = new_cumulative
    return result, k


def _fill_nearest(coarse: np.ndarray) -> np.ndarray:
    """Fill ``NaN`` cells with the value of the nearest valid cell.

    Args:
        coarse (np.ndarray): 2-D array with ``NaN`` gaps.

    Returns:
        np.ndarray: The filled array (unchanged if all or none are ``NaN``).
    """
    missing = np.isnan(coarse)
    if not missing.any() or missing.all():
        return coarse
    indices = scipy.ndimage.distance_transform_edt(missing, return_distances=False, return_indices=True)
    return coarse[tuple(indices)]


def _upsample(coarse: np.ndarray, k: int, shape: tuple[int, int]) -> np.ndarray:
    """Bilinear interpolation from cell centres (every ``k`` pixels) to every pixel.

    Args:
        coarse (np.ndarray): Coarse grid of cell values.
        k (int): Cell size in pixels.
        shape (tuple[int, int]): ``(rows, cols)`` of the output.

    Returns:
        np.ndarray: The interpolated array of shape ``shape``.
    """
    rows, cols = shape
    r = (np.arange(rows) + 0.5) / k - 0.5
    c = (np.arange(cols) + 0.5) / k - 0.5
    rr, cc = np.meshgrid(np.clip(r, 0, coarse.shape[0] - 1), np.clip(c, 0, coarse.shape[1] - 1), indexing="ij")
    return scipy.ndimage.map_coordinates(coarse, [rr, cc], order=1, mode="nearest")


def from_statistics(
    dsm_path: str,
    resolution: tuple[float, float] = defaults.DTM.RESOLUTION,
    footprints: gpd.GeoSeries | None = None,
    buffer: float = defaults.DTMStatistics.BUILDING_BUFFER,
    window_size: float = defaults.DTMStatistics.WINDOW_SIZE,
    percentile: float = defaults.DTMStatistics.PERCENTILE,
    grid_spacing: float = defaults.DTMStatistics.GRID_SPACING,
    bin_width: float = defaults.DTMStatistics.BIN_WIDTH,
    min_valid_fraction: float = defaults.DTMStatistics.MIN_VALID_FRACTION,
    detrend_iterations: int = defaults.DTMStatistics.DETREND_ITERATIONS,
    max_depression_depth: float | None = defaults.DTM.MAX_DEPRESSION_DEPTH,
    smooth: bool = defaults.DTMStatistics.SMOOTH,
    smoothing_sigma: float = defaults.DTMStatistics.SMOOTHING_SIGMA,
    nodata: float = defaults.DTM.NODATA,
    area_of_interest: gpd.GeoSeries | None = None,
    return_points: bool = False,
) -> np.ndarray | tuple[np.ndarray, gpd.GeoDataFrame]:
    """Compute a DTM as the moving-window low percentile of the DSM around each pixel.

    See the module docstring for the full methodology.

    Args:
        dsm_path (str): Path to the DSM raster (any CRS; warped onto a
            projected working grid).
        resolution (tuple[float, float]): ``(x, y)`` output resolution in metres.
        footprints (gpd.GeoSeries | None): Optional building footprints; pixels
            within ``buffer`` of any footprint are excluded.
        buffer (float): Distance (metres) added around every footprint before excluding it.
        window_size (float): Side (metres) of the square window centred on each pixel.
        percentile (float): Percentile (0-100) of the window's valid pixels taken as ground.
        grid_spacing (float): Spacing (metres) at which the percentile is evaluated
            before bilinear interpolation; much smaller than ``window_size``.
        bin_width (float): Elevation resolution (metres) of the percentile computation.
        min_valid_fraction (float): Minimum fraction of valid pixels in a window;
            emptier windows are filled from the nearest valid one.
        detrend_iterations (int): Number of slope-bias-correction passes; ``0`` disables it.
        max_depression_depth (float | None): Pixels in closed depressions deeper than
            this (metres) are not ground candidates (see
            :mod:`building_height.dtm._depressions`); ``None`` disables it.
        smooth (bool): Whether to Gaussian-smooth the final DTM.
        smoothing_sigma (float): Gaussian smoothing sigma in metres.
        nodata (float): Nodata value of the DSM (auto-resolved if ``None``); also
            written to output pixels without data.
        area_of_interest (gpd.GeoSeries | None): Optional area restricting where the
            DTM is computed (defaults to the DSM extent).
        return_points (bool): If ``True``, also return the window centres (every
            ``window_size / 4`` metres) with a ``height`` column.

    Returns:
        np.ndarray | tuple[np.ndarray, gpd.GeoDataFrame]: The DTM on the working
            grid; ``(dtm, points)`` if ``return_points`` is ``True``.

    Raises:
        ValueError: If there are no valid non-building pixels or no window has
            enough valid pixels.
    """
    nodata = resolve_nodata(dsm_path, nodata)
    img_bounds = projected_bounds(dsm_path, area_of_interest)
    dsm = read_on_grid(dsm_path, img_bounds, resolution, nodata=nodata)
    rows, cols = dsm.shape
    valid = np.isfinite(dsm)
    data_mask = valid.copy()
    building_mask = rasterize_building_mask(footprints, img_bounds, (cols, rows), buffer)
    valid &= ~building_mask
    if max_depression_depth is not None:
        valid &= ~deep_depressions(dsm, valid, resolution, max_depression_depth)
    if valid.sum() < 3:
        raise ValueError("No valid non-building DSM pixels to build a DTM from.")

    common = dict(
        resolution=resolution, window_size=window_size, grid_spacing=grid_spacing,
        percentile=percentile, min_valid_fraction=min_valid_fraction,
    )
    # First pass: raw elevations, coarse bins (the range can be large).
    coarse, k = moving_window_percentile(dsm, valid, bin_width=max(bin_width, 0.5), **common)
    coarse = _fill_nearest(coarse)
    if np.isnan(coarse).all():
        raise ValueError("No window had enough valid pixels; reduce min_valid_fraction or increase window_size.")

    for _ in range(detrend_iterations):
        sigma_cells = window_size / 4.0 / (k * min(resolution))
        trend_coarse = scipy.ndimage.gaussian_filter(coarse, sigma=sigma_cells, mode="nearest")
        trend = _upsample(trend_coarse, k, dsm.shape)
        residual = dsm - trend
        offset, _ = moving_window_percentile(
            residual, valid, bin_width=bin_width, value_range=(-30.0, 30.0), **common
        )
        coarse = trend_coarse + _fill_nearest(offset)

    result = _upsample(coarse, k, dsm.shape)
    if smooth:
        result = _smooth_preserving_nodata(result, resolution, smoothing_sigma)
    # No DSM data anywhere near (e.g. outside the flown area): leave nodata
    # rather than extrapolating a far-away window's value.
    far = scipy.ndimage.distance_transform_edt(~data_mask) * min(resolution) > window_size / 2
    result[far] = nodata

    if not return_points:
        return result

    step = max(1, int(round(window_size / 4.0 / (k * min(resolution)))))
    xmin, ymin, xmax, ymax = img_bounds.total_bounds
    pixel_x, pixel_y = (xmax - xmin) / cols, (ymax - ymin) / rows
    cr, cc = np.mgrid[0:coarse.shape[0]:step, 0:coarse.shape[1]:step]
    xs = xmin + (cc.ravel() + 0.5) * k * pixel_x
    ys = ymax - (cr.ravel() + 0.5) * k * pixel_y
    points = gpd.GeoDataFrame({"height": coarse[cr, cc].ravel()}, geometry=gpd.points_from_xy(xs, ys), crs=img_bounds.crs)
    points = points[(xs < xmax) & (ys > ymin) & points["height"].notna().to_numpy()].reset_index(drop=True)
    return result, points
