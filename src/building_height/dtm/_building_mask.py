"""Rasterize building footprints (plus a buffer) onto the working DSM grid.

The progressive morphological filter (:mod:`._ground_mask`) can only remove
an object from the "ground" surface if it is narrower than the *largest*
window it is run with -- a building or block wider than that (a real
possibility: buildings routinely span 50-150+ m, while a purely
statistical window schedule has to stay modest to keep runtime and
oversmoothing in check) is never fully eroded away, so pixels on top of it
(and, through the erosion/dilation windows, pixels near it too) can be
misclassified as ground.

When the caller already knows exactly where the buildings are (they are
passed footprint polygons), there is no reason to rely on the statistical
filter to *discover* that at all: this module rasterizes the footprints
(dilated by ``buffer``, same convention as
:func:`building_height._geometry.exclude_buildings`) onto the working grid
so :func:`building_height.dtm.statistics.from_statistics` can (1) replace
those pixels' elevation with their nearest non-building neighbour's before
running the morphological filter -- so the filter's erosion/dilation windows
never straddle an artificial building-height cliff, regardless of how wide
the building is -- and (2) hard-exclude them from the final ground mask, so
no seed is ever drawn from inside a known building even if the filter
(wrongly) thought a pixel there looked like ground.
"""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import rasterio as rio
import rasterio.features


def rasterize_building_mask(
    footprints: gpd.GeoSeries | None,
    img_bounds: gpd.GeoSeries,
    shape: tuple[int, int],
    buffer: float,
) -> np.ndarray:
    """Rasterize buffered building footprints onto the working DSM grid.

    Args:
        footprints (gpd.GeoSeries | None): Building footprint polygons, or ``None``.
        img_bounds (gpd.GeoSeries): Working raster extent and CRS (see
            :func:`building_height._raster.projected_bounds`).
        shape (tuple[int, int]): ``(width, height)`` of the working grid.
        buffer (float): Distance (metres) added around every footprint.

    Returns:
        np.ndarray: A boolean array of shape ``(height, width)``, ``True`` where a pixel
            falls inside a (buffered) building footprint. All ``False`` if
            ``footprints`` is ``None`` or empty.
    """
    width, height = shape
    if footprints is None or len(footprints) == 0:
        return np.zeros((height, width), dtype=bool)

    buffered = footprints.to_crs(img_bounds.crs).buffer(buffer)
    transform = rio.transform.from_bounds(*img_bounds.total_bounds, width, height)
    mask = rasterio.features.rasterize(
        [(geom, 1) for geom in buffered if not geom.is_empty],
        out_shape=(height, width),
        transform=transform,
        fill=0,
        dtype=np.uint8,
    )
    return mask.astype(bool)


def rasterize_building_values(
    footprints: gpd.GeoSeries,
    values: np.ndarray,
    img_bounds: gpd.GeoSeries,
    shape: tuple[int, int],
) -> np.ndarray:
    """Rasterize a per-building scalar (e.g. an estimated ground elevation) onto the working grid.

    Used by :func:`building_height.dtm.buildings.from_buildings` to stamp
    every pixel inside a footprint with that specific building's own
    computed ground elevation, exactly (not a TIN-interpolated approximation
    of it).

    Args:
        footprints (gpd.GeoSeries): Building footprint polygons, one row per ``values`` entry.
        values (np.ndarray): One elevation per footprint, same order as ``footprints``.
            ``NaN`` entries are skipped.
        img_bounds (gpd.GeoSeries): Working raster extent and CRS.
        shape (tuple[int, int]): ``(width, height)`` of the working grid.

    Returns:
        np.ndarray: A float array of shape ``(height, width)``, each footprint's pixels
            set to its own ``values`` entry, everywhere else ``NaN``.
    """
    width, height = shape
    transform = rio.transform.from_bounds(*img_bounds.total_bounds, width, height)

    geoms = footprints.to_crs(img_bounds.crs)
    shapes = [(geom, float(value)) for geom, value in zip(geoms, values) if not geom.is_empty and not np.isnan(value)]
    if not shapes:
        return np.full((height, width), np.nan)

    return rasterio.features.rasterize(shapes, out_shape=(height, width), transform=transform, fill=np.nan, dtype=np.float64)
