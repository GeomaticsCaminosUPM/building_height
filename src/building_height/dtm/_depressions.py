"""Masking of closed DSM depressions (excavations, basements, pools).

A pit several metres below the street is read as ground by any
low-percentile/lowest-mode method. Pits are found hydrologically: fill every
closed depression to its spill level (morphological reconstruction by
erosion) and flag pixels more than ``max_depth`` below it. Open terrain
drains to the raster border and is kept. Footprints and nodata are treated
as unknown low ground, never as barriers. Computed on a ~2 m grid.
"""

from __future__ import annotations

import numpy as np
import scipy.ndimage


def fill_depressions(surface: np.ndarray, max_iterations: int = 100_000) -> np.ndarray:
    """Fill every closed depression of ``surface`` up to its spill level.

    Args:
        surface (np.ndarray): 2-D float array without NaNs.
        max_iterations (int): Safety cap on the number of erosion steps.

    Returns:
        np.ndarray: The filled surface (``>= surface`` everywhere, equal on the border).
    """
    filled = np.full_like(surface, surface.max())
    filled[0, :], filled[-1, :], filled[:, 0], filled[:, -1] = surface[0, :], surface[-1, :], surface[:, 0], surface[:, -1]
    for _ in range(max_iterations):
        eroded = np.maximum(scipy.ndimage.grey_erosion(filled, size=(3, 3)), surface)
        if np.array_equal(eroded, filled):
            break
        filled = eroded
    return filled


def deep_depressions(
    dsm: np.ndarray,
    valid: np.ndarray,
    resolution: tuple[float, float],
    max_depth: float,
    work_resolution: float = 2.0,
) -> np.ndarray:
    """Boolean mask of pixels lying in a closed depression deeper than ``max_depth``.

    Args:
        dsm (np.ndarray): 2-D elevation array (``NaN`` = no data).
        valid (np.ndarray): Pixels with usable data; the rest is treated as
            unknown low ground, never as a barrier.
        resolution (tuple[float, float]): ``(x, y)`` pixel size of ``dsm`` in metres.
        max_depth (float): Minimum depth (metres) for a depression to be masked.
        work_resolution (float): Pixel size (metres) the fill is computed at.

    Returns:
        np.ndarray: A boolean array shaped like ``dsm``, ``True`` inside deep depressions.
    """
    factor = max(1, int(round(work_resolution / min(resolution))))
    rows, cols = dsm.shape
    pad_r, pad_c = (-rows) % factor, (-cols) % factor
    values = np.where(valid, dsm, np.nan)
    values = np.pad(values, ((0, pad_r), (0, pad_c)), constant_values=np.nan)
    blocks = values.reshape(values.shape[0] // factor, factor, values.shape[1] // factor, factor)
    with np.errstate(all="ignore"):
        import warnings

        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            # Block minimum: a depression is detected from its lowest pixels.
            coarse = np.nanmin(blocks, axis=(1, 3))
    unknown = np.isnan(coarse)
    if unknown.all():
        return np.zeros_like(valid, dtype=bool)
    low = np.nanmin(coarse) - 100.0
    surface = np.where(unknown, low, coarse)
    depth = fill_depressions(surface) - surface
    pit = (depth > max_depth) & ~unknown
    pit = np.repeat(np.repeat(pit, factor, axis=0), factor, axis=1)[:rows, :cols]
    # Pixel level: within a flagged block only drop pixels that are really
    # low (the block minimum may come from a few pixels at a pit's rim).
    filled_level = np.repeat(np.repeat(np.where(unknown, np.nan, surface + depth), factor, axis=0), factor, axis=1)[:rows, :cols]
    with np.errstate(invalid="ignore"):
        return pit & valid & (dsm < filled_level - max_depth)


def write_depression_free_dsm(
    dsm_path: str,
    output_path: str,
    img_bounds,
    resolution: tuple[float, float],
    nodata: float,
    max_depth: float,
    footprints=None,
    footprint_buffer: float = 1.0,
) -> int:
    """Write the DSM, warped onto the working grid, with deep depressions set to ``nodata``.

    Used by the methods that sample the DSM from a file
    (:func:`building_height.dtm.from_streets`, :func:`building_height.dtm.from_buildings`).

    Args:
        dsm_path (str): Source DSM.
        output_path (str): GeoTIFF to write.
        img_bounds (gpd.GeoSeries): Working extent (projected CRS).
        resolution (tuple[float, float]): ``(x, y)`` working pixel size in metres.
        nodata (float): Nodata value written to masked pixels.
        max_depth (float): Minimum depression depth (metres) to mask.
        footprints (gpd.GeoSeries | None): Optional building footprints, treated as unknown ground.
        footprint_buffer (float): Buffer (metres) around footprints treated as unknown.

    Returns:
        int: The number of pixels masked.
    """
    import rasterio as rio

    from .._raster import grid_transform, read_on_grid
    from ._building_mask import rasterize_building_mask

    dsm = read_on_grid(dsm_path, img_bounds, resolution, nodata=nodata)
    rows, cols = dsm.shape
    valid = np.isfinite(dsm) & ~rasterize_building_mask(footprints, img_bounds, (cols, rows), footprint_buffer)
    pits = deep_depressions(dsm, valid, resolution, max_depth)
    dsm[pits] = np.nan
    fill = nodata if nodata is not None and not np.isnan(nodata) else -32767.0
    dsm[np.isnan(dsm)] = fill
    transform, _ = grid_transform(img_bounds, resolution)
    with rio.open(output_path, "w", driver="GTiff", width=cols, height=rows, count=1, dtype="float32",
                  crs=img_bounds.crs, transform=transform, nodata=fill) as dst:
        dst.write(dsm.astype("float32"), 1)
    return int(pits.sum())
