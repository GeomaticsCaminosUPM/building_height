"""Copernicus DEM GLO-30 access, and its handoff into building_height.

GLO-30 is a free global 30 m surface model. The window of the area is read by
:mod:`pygeofeatures.terrain` from the public bucket, without a key.

This DSM is not turned into a height estimate by this module directly.
It is hand off to building_height's own tested DTM and height pipeline
(dtm.from_buildings, height.building_height), the same functions used
on a real local DSM in the reference tier (see calibration/reference.py),
so the exact same extraction logic runs on both, and any measured
difference in the calibration step reflects the DSM's own quality, not
a difference in how height gets computed from it.
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import numpy as np
import rasterio
from pygeofeatures.terrain import copernicus_dem
from rasterio.warp import Resampling, calculate_default_transform, reproject
from building_height.preprocessing import area_of_interest

# A real failure mode found by testing against a hillside neighborhood
# next to a ravine: from_statistics' sliding-window ground percentile
# can badly misread terrain on steep slopes, producing "heights" of
# hundreds of meters, obviously the local elevation change, not a
# building. building_height itself only filters negative heights
# (min_height); this bound catches implausibly large ones too --
# ordinary buildings are not 100m+ tall.
MIN_PLAUSIBLE_HEIGHT_M = 1.0
MAX_PLAUSIBLE_HEIGHT_M = 60.0

def download_dsm(
    footprints: gpd.GeoDataFrame, cache_dir: Path, margin_deg: float = 0.02
) -> Path | None:
    """The GLO-30 pixels covering the footprints, as a local EPSG:4326 GeoTIFF.

    Args:
        footprints (gpd.GeoDataFrame): Footprints in EPSG:4326.
        cache_dir (Path): Cache directory.
        margin_deg (float): Margin added around the footprints' bounds, in degrees.

    Returns:
        Path | None: Path to the crop, or ``None`` if no tile is published
            for this AOI (a few GLO-30 tiles are withheld).
    """
    minlon, minlat, maxlon, maxlat = footprints.total_bounds
    box = (minlon - margin_deg, minlat - margin_deg, maxlon + margin_deg, maxlat + margin_deg)
    try:
        return copernicus_dem.download(box, cache_dir)
    except ValueError:
        return None


def reproject_to_utm(src_path: Path, dst_path: Path, dst_crs) -> Path:
    """Reproject the EPSG:4326 DSM crop to a metric (UTM) CRS.

    Args:
        src_path (Path): Source raster path.
        dst_path (Path): Output raster path.
        dst_crs (pyproj.CRS): Target CRS.

    Returns:
        Path: ``dst_path``.
    """
    with rasterio.open(src_path) as src:
        transform, width, height = calculate_default_transform(
            src.crs, dst_crs, src.width, src.height, *src.bounds
        )
        profile = src.profile.copy()
        profile.update(crs=dst_crs, transform=transform, width=width, height=height)

        with rasterio.open(dst_path, "w", **profile) as dst:
            reproject(
                source=rasterio.band(src, 1),
                destination=rasterio.band(dst, 1),
                src_transform=src.transform,
                src_crs=src.crs,
                dst_transform=transform,
                dst_crs=dst_crs,
                resampling=Resampling.bilinear,
            )
    return dst_path


def _estimate_terrain_relief_m(dsm_path: Path, nodata: float | None) -> float:
    """Estimate terrain relief as max minus min elevation of the DSM crop.

    Cheap gate before running the slower building_height pipeline.

    Args:
        dsm_path (Path): DSM raster path.
        nodata (float | None): Nodata value to ignore.

    Returns:
        float: Elevation range in metres, 0.0 if all nodata.
    """
    with rasterio.open(dsm_path) as src:
        array = src.read(1).astype(float)
    if nodata is not None:
        array = np.where(array == nodata, np.nan, array)
    if np.all(np.isnan(array)):
        return 0.0
    return float(np.nanmax(array) - np.nanmin(array))


# Above this much elevation relief across the AOI, from_statistics'
# ground-percentile approach is not trusted: a real failure mode found
# by testing against a hillside neighborhood next to a ravine, where
# terrain relief was misread as building height, producing "heights" of
# hundreds of meters. A heuristic threshold, not independently
# validated against a labeled set of flat vs. steep AOIs: real
# buildings in this project's cities are not 60m tall (see
# MAX_PLAUSIBLE_HEIGHT_M below), so an AOI where the terrain itself
# already spans close to that range is treated as too likely to fail
# this way to be worth the extraction cost.
MAX_TRUSTED_TERRAIN_RELIEF_M = 25.0


def estimate_height_from_copernicus(
    footprints: gpd.GeoDataFrame,
    cache_dir: Path,
    resolution: tuple[float, float] = (30.0, 30.0),
    dtm_method: str = "from_statistics",
) -> "gpd.GeoDataFrame | None":
    """Download Copernicus GLO-30 for the footprints and run building_height on it.

    Args:
        footprints (gpd.GeoDataFrame): Footprints with an ``id`` column, in EPSG:4326.
        cache_dir (Path): Cache directory.
        resolution (tuple[float, float]): ``(x, y)`` pixel size in metres.
        dtm_method (str): ``"from_statistics"`` (default) or
            ``"from_buildings"``. The latter failed on GLO-30: its 8m ring
            is thinner than a 30m pixel, giving negative/near-zero heights.

    Returns:
        gpd.GeoDataFrame | None: ``id``, ``roof_elevation``,
            ``ground_elevation`` and ``building_height`` (implausible values set
            to NaN), or ``None`` if no tile covers the AOI or terrain relief
            exceeds ``MAX_TRUSTED_TERRAIN_RELIEF_M``.

    Raises:
        ValueError: If ``dtm_method`` is unknown.
    """
    from building_height import dtm, height
    from building_height._raster import resolve_nodata, save_raster

    raw_path = download_dsm(footprints, cache_dir)
    if raw_path is None:
        return None

    utm_crs = footprints.estimate_utm_crs()
    utm_path = cache_dir / (raw_path.stem + "_utm.tif")
    if not utm_path.exists():
        reproject_to_utm(raw_path, utm_path, utm_crs)

    footprints_utm = footprints[["id", "geometry"]].to_crs(utm_crs).copy()
    aoi = area_of_interest(footprints_utm, margin=200, crs=utm_crs)
    nodata = resolve_nodata(str(utm_path))

    relief = _estimate_terrain_relief_m(utm_path, nodata)
    if relief > MAX_TRUSTED_TERRAIN_RELIEF_M:
        from building_height.remote._logging import get_logger

        get_logger(__name__).warning(
            "Copernicus DSM: %.0fm of elevation relief across this AOI, above the %.0fm "
            "trusted threshold, likely real terrain (a hillside, a ravine) rather "
            "than building height. Skipping extraction for this AOI rather than risking the "
            "same failure mode found before (heights of hundreds of meters).",
            relief, MAX_TRUSTED_TERRAIN_RELIEF_M,
        )
        return None

    if dtm_method == "from_buildings":
        dtm_array = dtm.from_buildings(
            str(utm_path), footprints_utm, resolution=resolution, area_of_interest=aoi, nodata=nodata
        )
    elif dtm_method == "from_statistics":
        dtm_array = dtm.from_statistics(
            str(utm_path), resolution=resolution, footprints=footprints_utm.geometry,
            area_of_interest=aoi, nodata=nodata,
        )
    else:
        raise ValueError(f"unknown dtm_method {dtm_method!r}")

    dtm_path = cache_dir / (raw_path.stem + f"_dtm_{dtm_method}.tif")
    save_raster(str(dtm_path), dtm_array, bounds=aoi, nodata=nodata)

    result = height.building_height(
        str(utm_path), str(dtm_path), footprints_utm, resolution=resolution, nodata=nodata, min_height=None
    )
    implausible = (result["building_height"] < MIN_PLAUSIBLE_HEIGHT_M) | (
        result["building_height"] > MAX_PLAUSIBLE_HEIGHT_M
    )
    result.loc[implausible, "building_height"] = float("nan")
    return result[["id", "roof_elevation", "ground_elevation", "building_height"]]
