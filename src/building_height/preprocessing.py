"""Warp a raw drone DSM to a projected, metric working copy.

Drone DSMs are often ~10 cm and in EPSG:4326. :func:`prepare_dsm` reprojects
to UTM at e.g. 0.5 m with *average* resampling, optionally cropped: much
faster for every other function and less noisy.
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import numpy as np
import rasterio as rio
from rasterio.warp import Resampling, reproject, transform_bounds

from ._raster import resolve_nodata

__all__ = ["area_of_interest", "prepare_dsm"]

GDAL_CACHE_MB = 256
"""GDAL block cache (MB) while warping."""
WARP_MEMORY_MB = 256
"""GDAL warp buffer (MB)."""


def area_of_interest(footprints: gpd.GeoDataFrame | gpd.GeoSeries, margin: float = 150.0, crs=None) -> gpd.GeoSeries:
    """Bounding box of the footprints, enlarged by ``margin`` metres.

    Use this instead of ``footprints.union_all().buffer(margin)``: buffering
    the dissolved union of thousands of footprints takes GBs of memory
    (3 GB for 1464 buildings), while only its bounds are ever used.

    Args:
        footprints (gpd.GeoDataFrame | gpd.GeoSeries): Building footprints.
        margin (float): Margin around the bounding box in metres.
        crs (Any): Projected output CRS; defaults to the footprints' UTM zone.

    Returns:
        gpd.GeoSeries: A single rectangle in ``crs``.
    """
    from shapely.geometry import box

    crs = crs if crs is not None else footprints.estimate_utm_crs()
    minx, miny, maxx, maxy = footprints.to_crs(crs).total_bounds
    return gpd.GeoSeries([box(minx - margin, miny - margin, maxx + margin, maxy + margin)], crs=crs)


def prepare_dsm(
    dsm_path: str | Path,
    output_path: str | Path,
    resolution: float = 0.5,
    crs=None,
    area_of_interest: gpd.GeoSeries | gpd.GeoDataFrame | None = None,
    nodata: float | None = None,
    overwrite: bool = False,
) -> Path:
    """Warp a DSM to a projected, metric working copy (averaging resampling).

    Args:
        dsm_path (str | Path): Source DSM (any CRS, any resolution).
        output_path (str | Path): Destination GeoTIFF.
        resolution (float): Output pixel size in metres.
        crs (Any): Output CRS; defaults to the UTM zone of the DSM's centre.
        area_of_interest (gpd.GeoSeries | gpd.GeoDataFrame | None): Optional geometry;
            the output is cropped to its bounding box (intersected with the DSM extent).
        nodata (float | None): Source nodata value (auto-resolved if ``None``).
        overwrite (bool): Rebuild ``output_path`` even if it already exists.

    Returns:
        Path: ``output_path`` (float32 GeoTIFF, nodata ``-32767``).

    Raises:
        ValueError: If ``area_of_interest`` does not overlap the DSM.
    """
    output_path = Path(output_path)
    if output_path.exists() and not overwrite:
        return output_path
    nodata = resolve_nodata(str(dsm_path), nodata)

    with rio.open(dsm_path) as src:
        if crs is None:
            centre = gpd.GeoSeries(gpd.points_from_xy([(src.bounds.left + src.bounds.right) / 2], [(src.bounds.bottom + src.bounds.top) / 2]), crs=src.crs)
            crs = centre.estimate_utm_crs()
        left, bottom, right, top = transform_bounds(src.crs, crs, *src.bounds)
        if area_of_interest is not None:
            a_left, a_bottom, a_right, a_top = area_of_interest.to_crs(crs).total_bounds
            left, bottom, right, top = max(left, a_left), max(bottom, a_bottom), min(right, a_right), min(top, a_top)
            if left >= right or bottom >= top:
                raise ValueError("area_of_interest does not overlap the DSM.")
        # Snap to a multiple of the resolution so repeated runs give the same grid.
        left, bottom = np.floor(left / resolution) * resolution, np.floor(bottom / resolution) * resolution
        right, top = np.ceil(right / resolution) * resolution, np.ceil(top / resolution) * resolution
        width, height = int(round((right - left) / resolution)), int(round((top - bottom) / resolution))
        transform = rio.transform.from_origin(left, top, resolution, resolution)

        profile = {
            "driver": "GTiff", "dtype": "float32", "count": 1, "crs": crs, "transform": transform,
            "width": width, "height": height, "nodata": -32767.0, "compress": "deflate",
            "predictor": 3, "tiled": True, "blockxsize": 512, "blockysize": 512, "BIGTIFF": "IF_SAFER",
        }
        output_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = output_path.with_suffix(".part.tif")
        # Bounded memory: small GDAL block cache and warp buffer (a striped,
        # untiled 0.1 m source otherwise fills GBs of cache).
        with rio.Env(GDAL_CACHEMAX=GDAL_CACHE_MB), rio.open(tmp, "w", **profile) as dst:
            reproject(
                source=rio.band(src, 1),
                destination=rio.band(dst, 1),
                # Georeferencing comes from the datasets themselves; passing
                # src_transform/dst_transform explicitly makes rasterio read
                # the whole source into memory (4 GB for a 0.1 m drone DSM).
                src_nodata=None if np.isnan(nodata) else nodata,
                dst_nodata=-32767.0,
                resampling=Resampling.average,
                num_threads=2,
                warp_mem_limit=WARP_MEMORY_MB,
            )
    tmp.replace(output_path)
    return output_path
