"""DTM method 4: a global bare-earth DTM aligned to the DSM.

The global DTM (default FABDEM, read by ``pygeofeatures.terrain``) is
resampled onto the working grid and shifted by a constant vertical offset:
the mode of ``DSM - global`` over pixels away from footprints (mostly
ground, so the mode is the datum difference; cars/trees only add a positive
tail). At 15 to 30 m it only captures the large-scale terrain; expect 1-3 m local
errors in built-up areas.
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import numpy as np
import rasterio as rio
import scipy.ndimage
import shapely
from pygeofeatures import terrain

from .. import defaults
from .._raster import projected_bounds, read_on_grid, resolve_nodata
from ._building_mask import rasterize_building_mask


def estimate_vertical_offset(
    dsm: np.ndarray,
    reference: np.ndarray,
    exclude: np.ndarray | None = None,
    bin_width: float = defaults.DTMGlobal.OFFSET_BIN_WIDTH,
) -> float:
    """Most frequent ``dsm - reference`` difference over the non-excluded pixels.

    Args:
        dsm (np.ndarray): DSM array.
        reference (np.ndarray): Reference terrain (e.g. global DTM) on the same grid.
        exclude (np.ndarray | None): Optional boolean mask of pixels to ignore (buildings).
        bin_width (float): Histogram bin width in metres.

    Returns:
        float: The vertical offset to *add* to ``reference`` to match the DSM's ground.

    Raises:
        ValueError: If the DSM and reference share no valid pixels.
    """
    use = np.isfinite(dsm) & np.isfinite(reference)
    if exclude is not None:
        use &= ~exclude
    difference = (dsm - reference)[use]
    if difference.size == 0:
        raise ValueError("No overlapping valid pixels between the DSM and the reference DTM.")
    low, high = np.percentile(difference, [0.5, 99.5])
    edges = np.arange(low, high + bin_width, bin_width)
    if len(edges) < 3:
        return float(np.median(difference))
    hist, edges = np.histogram(difference, bins=edges)
    hist = scipy.ndimage.gaussian_filter1d(hist.astype(float), sigma=max(1.0, 0.3 / bin_width))
    mode = 0.5 * (edges[hist.argmax()] + edges[hist.argmax() + 1])
    near = difference[np.abs(difference - mode) <= 0.5]
    return float(np.median(near)) if near.size else float(mode)


def from_global(
    dsm_path: str,
    resolution: tuple[float, float] = defaults.DTM.RESOLUTION,
    footprints: gpd.GeoSeries | None = None,
    global_dem_path: str | None = None,
    source: str = defaults.DTMGlobal.SOURCE,
    vertical_offset: str | float | None = defaults.DTMGlobal.VERTICAL_OFFSET,
    offset_buffer: float = defaults.DTMGlobal.OFFSET_BUILDING_BUFFER,
    offset_bin_width: float = defaults.DTMGlobal.OFFSET_BIN_WIDTH,
    resampling: str = defaults.DTMGlobal.RESAMPLING,
    cache_dir: str | Path | None = None,
    nodata: float = defaults.DTM.NODATA,
    area_of_interest: gpd.GeoSeries | None = None,
    return_offset: bool = False,
) -> np.ndarray | tuple[np.ndarray, float]:
    """Compute a DTM from a global terrain model aligned to the DSM.

    See the module docstring for the full methodology.

    Args:
        dsm_path (str): Path to the DSM raster.
        resolution (tuple[float, float]): ``(x, y)`` output resolution in metres.
        footprints (gpd.GeoSeries | None): Building footprints, excluded (with
            ``offset_buffer``) when estimating the vertical offset. Strongly recommended.
        global_dem_path (str | None): Global DEM raster to use. If ``None``, a
            crop of ``source`` is downloaded (and cached).
        source (str): Source of ``pygeofeatures.terrain.load``: ``"fabdem"`` (non commercial use only),
            ``"gem15"`` (15 m), ``"gedtm30"``, ``"copernicus"`` or an OpenTopography model.
        vertical_offset (str | float | None): ``"auto"`` (see :func:`estimate_vertical_offset`),
            metres to add to the global DEM, or ``None`` for no correction.
        offset_buffer (float): Exclusion buffer (metres) around footprints for the
            offset estimate.
        offset_bin_width (float): Histogram bin width (metres) for the offset estimate.
        resampling (str): GDAL resampling name (``"cubic"``, ``"bilinear"``, ...).
        cache_dir (str | Path | None): Download cache directory; ``None`` = that of pygeofeatures.
        nodata (float): Nodata value of the DSM (auto-resolved if ``None``); also
            written to output pixels without data.
        area_of_interest (gpd.GeoSeries | None): Optional area restricting where the DTM is computed.
        return_offset (bool): If ``True``, return ``(dtm, offset)``.

    Returns:
        np.ndarray | tuple[np.ndarray, float]: The DTM on the working grid, or
            ``(dtm, offset)`` if ``return_offset`` is ``True``.

    Raises:
        ValueError: If the global DEM does not cover the area of interest.
    """
    nodata = resolve_nodata(dsm_path, nodata)
    img_bounds = projected_bounds(dsm_path, area_of_interest)
    if global_dem_path is None:
        west, south, east, north = img_bounds.to_crs(4326).total_bounds
        pad = defaults.DTMGlobal.DOWNLOAD_MARGIN
        box = gpd.GeoSeries([shapely.box(west - pad, south - pad, east + pad, north + pad)], crs=4326)
        global_dem_path = str(terrain.load(box, cache_dir, source=source, margin=0.0))

    reference = read_on_grid(str(global_dem_path), img_bounds, resolution, resampling=rio.enums.Resampling[resampling])
    if np.isnan(reference).all():
        raise ValueError(f"The global DEM {global_dem_path} does not cover the area of interest.")

    if vertical_offset == "auto":
        dsm = read_on_grid(dsm_path, img_bounds, resolution, nodata=nodata)
        rows, cols = dsm.shape
        exclude = rasterize_building_mask(footprints, img_bounds, (cols, rows), offset_buffer)
        offset = estimate_vertical_offset(dsm, reference, exclude, offset_bin_width)
    elif vertical_offset is None:
        offset = 0.0
    else:
        offset = float(vertical_offset)

    result = reference + offset
    result[np.isnan(result)] = nodata
    return (result, offset) if return_offset else result
