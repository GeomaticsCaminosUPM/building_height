"""Turn a sampled DSM pixel window back into (x, y, z) point coordinates.

:func:`building_height._raster.sample_raster` returns pixel arrays cropped to
each geometry's bounds but without explicit coordinates. Plane fitting
(:func:`building_height._geometry.fit_plane_gradient`) needs real ``(x, y,
z)`` points, so this module reconstructs pixel-center coordinates from the
geometry's bounding box and the returned array shape -- the same convention
``rasterio.transform.from_bounds`` uses.
"""

from __future__ import annotations

import geopandas as gpd
import numpy as np
from pyproj import CRS
from shapely.geometry.base import BaseGeometry


def window_to_metric_points(
    pixels: np.ndarray,
    geometry: BaseGeometry,
    dsm_crs,
    working_crs: CRS,
    nodata: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Convert a sampled window into metric ``(x, y, z)`` points, whatever the DSM's own CRS is.

    :func:`building_height._raster.sample_raster` reprojects the sampling
    geometry to the raster's own CRS internally before masking, so the pixel
    window it returns is only geometrically consistent with ``geometry``
    reprojected to ``dsm_crs`` -- exactly reproduced here -- and the resulting
    pixel-center coordinates are then reprojected to ``working_crs`` (a
    projected/metric CRS) so a plane can be fit in real distance units even
    when the DSM itself is stored in a geographic CRS.

    Args:
        pixels (np.ndarray): Array as returned by :func:`building_height._raster.sample_raster`.
        geometry (BaseGeometry): The geometry that was sampled, in ``working_crs``.
        dsm_crs (Any): CRS of the DSM raster that produced ``pixels``.
        working_crs (CRS): Target projected CRS for the returned ``x, y``.
        nodata (float): Nodata sentinel to exclude.

    Returns:
        tuple[np.ndarray, np.ndarray, np.ndarray]: ``(x, y, z)`` 1-D arrays in ``working_crs`` units (typically metres).
    """
    geometry_in_dsm_crs = gpd.GeoSeries([geometry], crs=working_crs).to_crs(dsm_crs).iloc[0]
    x, y, z = window_to_points(pixels, geometry_in_dsm_crs.bounds, nodata)
    if len(x) == 0:
        return x, y, z
    points = gpd.GeoSeries(gpd.points_from_xy(x, y), crs=dsm_crs).to_crs(working_crs)
    return points.x.to_numpy(), points.y.to_numpy(), z


def window_to_points(pixels: np.ndarray, bounds: tuple[float, float, float, float], nodata: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Convert a cropped ``(1, rows, cols)`` elevation window into valid ``(x, y, z)`` points.

    Args:
        pixels (np.ndarray): Array as returned by
            :func:`building_height._raster.sample_raster` for one geometry,
            shape ``(bands, rows, cols)``.
        bounds (tuple[float, float, float, float]): ``(minx, miny, maxx, maxy)``
            of the geometry the window was cropped to.
        nodata (float): Nodata sentinel to exclude.

    Returns:
        tuple[np.ndarray, np.ndarray, np.ndarray]: ``(x, y, z)`` 1-D arrays of valid pixel-center coordinates and elevations.
    """
    elevation = pixels[0, :, :].astype(np.float64)
    rows, cols = elevation.shape
    minx, miny, maxx, maxy = bounds

    valid = (elevation != nodata) & ~np.isnan(elevation)
    row_idx, col_idx = np.where(valid)
    if len(row_idx) == 0:
        return np.array([]), np.array([]), np.array([])

    x = minx + (col_idx + 0.5) / cols * (maxx - minx)
    y = maxy - (row_idx + 0.5) / rows * (maxy - miny)
    z = elevation[row_idx, col_idx]
    return x, y, z
