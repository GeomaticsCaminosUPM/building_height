"""Per-chunk low-percentile ground seed extraction, on a sliding window grid.

Slides a ``chunk_size``-metre square window across the DSM array every
``stride`` metres (``stride`` smaller than ``chunk_size``, so consecutive
windows overlap) and, from each window's valid (non-nodata, non-building)
pixels, draws one ground seed: the *actual pixel* whose elevation is closest
to the window's ``percentile``-th percentile. Overlapping the windows this
way decouples seed spacing from the neighbourhood size the percentile is
computed over -- a wide window still gives each percentile estimate enough
pixels to be statistically meaningful, while the smaller stride still yields
a seed roughly every ``stride`` metres rather than only every ``chunk_size``.

Using a low percentile (default 5th) rather than the window's minimum is a
compromise between two failure modes -- taking the true minimum chases
single noisy low pixels (a pit, a sensor artifact), while taking the
mean/median would be biased upward by any vegetation, cars, or unmapped
structures the window happens to contain (there is no footprint to tell this
method those pixels aren't ground). A per-window low percentile is a coarse
but robust, footprint-independent way to still find the ground surface in
exactly the areas the morphological filter (window-based opening) struggles
with: dense vegetation clumps and buildings without a mapped footprint,
neither of which an opening-based filter can reliably tell apart from a
genuinely broad, flat elevated surface.

Snapping to a real pixel (rather than just recording the percentile value at
the window's centroid) keeps every seed an actual DSM measurement at an
actual location, consistent with how :mod:`.streets` produces its seeds.
"""

from __future__ import annotations

import geopandas as gpd
import numpy as np


def chunk_percentile_points(
    dsm: np.ndarray,
    valid: np.ndarray,
    img_bounds: gpd.GeoSeries,
    resolution: tuple[float, float],
    chunk_size: float,
    stride: float,
    percentile: float,
    min_valid_fraction: float,
) -> gpd.GeoDataFrame:
    """Extract one low-percentile ground seed per sliding-window chunk.

    Args:
        dsm: 2-D elevation array.
        valid: Boolean mask, ``True`` where ``dsm`` is usable ground-candidate
            data (already excludes nodata and, if applicable, known buildings).
        img_bounds: Working raster extent and CRS.
        resolution: ``(x, y)`` pixel size in metres -- the DSM may have been
            resampled to any resolution, so chunk/stride sizes are always
            converted to pixels through this, not assumed.
        chunk_size: Side length (metres) of each square window.
        stride: Spacing (metres) between consecutive window origins; smaller
            than ``chunk_size`` gives overlapping windows and denser seeds.
        percentile: Percentile (0-100) of each window's valid pixels to draw as its seed.
        min_valid_fraction: Minimum fraction of a window's pixels that must be
            valid for it to yield a seed.

    Returns:
        A GeoDataFrame of Point geometries with a ``height`` column, one row
        per window that had enough valid data.
    """
    height_px, width_px = dsm.shape
    chunk_px_x = max(1, int(round(chunk_size / resolution[0])))
    chunk_px_y = max(1, int(round(chunk_size / resolution[1])))
    stride_px_x = max(1, int(round(stride / resolution[0])))
    stride_px_y = max(1, int(round(stride / resolution[1])))
    min_valid_pixels = min_valid_fraction * chunk_px_x * chunk_px_y

    xmin, ymin, xmax, ymax = img_bounds.total_bounds

    xs: list[float] = []
    ys: list[float] = []
    heights: list[float] = []
    seen_pixels: set[tuple[int, int]] = set()

    row_starts = list(range(0, max(height_px - chunk_px_y, 0) + 1, stride_px_y)) or [0]
    col_starts = list(range(0, max(width_px - chunk_px_x, 0) + 1, stride_px_x)) or [0]

    for row0 in row_starts:
        row1 = min(row0 + chunk_px_y, height_px)
        for col0 in col_starts:
            col1 = min(col0 + chunk_px_x, width_px)

            chunk_valid = valid[row0:row1, col0:col1]
            if chunk_valid.sum() < min_valid_pixels:
                continue

            chunk_dsm = dsm[row0:row1, col0:col1]
            values = chunk_dsm[chunk_valid]
            target = np.percentile(values, percentile)

            local_rows, local_cols = np.where(chunk_valid)
            nearest = np.argmin(np.abs(values - target))
            r, c = int(local_rows[nearest] + row0), int(local_cols[nearest] + col0)

            # Overlapping windows can independently pick the same pixel as
            # their closest-to-percentile match; only keep it once.
            if (r, c) in seen_pixels:
                continue
            seen_pixels.add((r, c))

            xs.append(xmin + (c + 0.5) / width_px * (xmax - xmin))
            ys.append(ymax - (r + 0.5) / height_px * (ymax - ymin))
            heights.append(float(dsm[r, c]))

    return gpd.GeoDataFrame({"height": heights}, geometry=gpd.points_from_xy(xs, ys), crs=img_bounds.crs)
