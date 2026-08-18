"""Copernicus DEM GLO-30 access, and its handoff into building_height.

GLO-30 is a public, free, 30m global DSM, published as Cloud Optimized
GeoTIFFs on AWS Open Data (bucket copernicus-dem-30m, eu-central-1, no
authentication, no request payment).
.

Being a COG on a plain HTTPS/S3 endpoint, this module reads only the
AOI's own pixel window (via rasterio's own HTTP range-request support,
GDAL's /vsicurl/ under the hood), the same pattern this project's
sibling risk_viewer already uses for Vs30 and WorldPop
(scripts/geodata/build_vs30.py), not a full-tile download.

This DSM is not turned into a height estimate by this module directly.
It is hand off to building_height's own tested DTM and height pipeline
(dtm.from_buildings, height.building_height), the same functions used
on a real local DSM in the reference tier (see calibration/reference.py),
so the exact same extraction logic runs on both, and any measured
difference in the calibration step reflects the DSM's own quality, not
a difference in how height gets computed from it.
"""

from __future__ import annotations

import math
from pathlib import Path

import geopandas as gpd
import numpy as np
import rasterio
from rasterio.warp import Resampling, calculate_default_transform, reproject

# A real failure mode found by testing against Lomas del Centinela
# (a hillside neighborhood next to a barranca/ravine, see risk_viewer):
# from_statistics' sliding-window ground percentile can badly misread
# terrain on steep slopes, producing "heights" of hundreds of meters,
# obviously the local elevation change, not a building. building_height
# itself only filters negative heights (min_height); this bound catches
# implausibly large ones too, real buildings in this project's cities
# are not 100m+ tall.
MIN_PLAUSIBLE_HEIGHT_M = 1.0
MAX_PLAUSIBLE_HEIGHT_M = 60.0

TILE_URL_TEMPLATE = (
    "https://copernicus-dem-30m.s3.amazonaws.com/"
    "Copernicus_DSM_COG_10_{ns}{lat:02d}_00_{ew}{lon:03d}_00_DEM/"
    "Copernicus_DSM_COG_10_{ns}{lat:02d}_00_{ew}{lon:03d}_00_DEM.tif"
)


def _tiles_covering_bounds(minlon: float, minlat: float, maxlon: float, maxlat: float) -> list[tuple[int, int]]:
    lon0, lon1 = math.floor(minlon), math.floor(maxlon)
    lat0, lat1 = math.floor(minlat), math.floor(maxlat)
    return [(lat, lon) for lat in range(lat0, lat1 + 1) for lon in range(lon0, lon1 + 1)]


def _tile_url(lat: int, lon: int) -> str:
    # Upper-case, unlike GHS-BUILT-H's tile names: S3 keys are
    # case-sensitive and the real bucket listing confirmed "N"/"S"/"E"/"W",
    # not "n"/"s"/"e"/"w" (a real bug caught by testing this against a
    # live download instead of assuming the two datasets share a
    # convention).
    ns = "N" if lat >= 0 else "S"
    ew = "E" if lon >= 0 else "W"
    return TILE_URL_TEMPLATE.format(ns=ns, lat=abs(lat), ew=ew, lon=abs(lon))


def download_dsm(
    footprints: gpd.GeoDataFrame, cache_dir: Path, margin_deg: float = 0.02
) -> Path | None:
    """Crops the Copernicus GLO-30 tile(s) covering the footprints' extent
    to a local GeoTIFF (EPSG:4326), via a windowed read, not a full-tile
    download. Returns None if no tile is published for this AOI (rare,
    a handful of GLO-30 tiles are still withheld, see this dataset's own
    AWS registry page)."""
    minlon, minlat, maxlon, maxlat = footprints.total_bounds
    minlon, minlat = minlon - margin_deg, minlat - margin_deg
    maxlon, maxlat = maxlon + margin_deg, maxlat + margin_deg

    cache_dir.mkdir(parents=True, exist_ok=True)
    dest = cache_dir / f"copernicus_glo30_{minlon:.3f}_{minlat:.3f}_{maxlon:.3f}_{maxlat:.3f}.tif".replace("-", "m")
    if dest.exists():
        return dest

    tiles = _tiles_covering_bounds(minlon, minlat, maxlon, maxlat)
    windows = []
    # GDAL_HTTP_MAX_RETRY/GDAL_HTTP_RETRY_DELAY: GDAL's own native retry
    # for /vsicurl/ HTTP range requests, transient failures only (it
    # already treats a real 404 as final, not retryable). This is the
    # correct place for retry logic here, not a Python-level wrapper
    # around rasterio.open, since GDAL is the one actually issuing and
    # re-issuing the HTTP range requests as pixel windows are read.
    from rasterio.merge import merge

    with rasterio.Env(GDAL_HTTP_MAX_RETRY=3, GDAL_HTTP_RETRY_DELAY=2):
        for lat, lon in tiles:
            url = f"/vsicurl/{_tile_url(lat, lon)}"
            try:
                src = rasterio.open(url)
            except rasterio.errors.RasterioIOError:
                # Either a real 404 (this tile is withheld/does not
                # exist, see this function's docstring) or a transient
                # failure that GDAL's own retries above already
                # exhausted, either way there is nothing more to do for
                # this specific tile.
                continue
            windows.append(src)

        if not windows:
            return None

        # Mosaic the (usually just one, occasionally two or four at a
        # tile boundary) covering tiles, cropped to the padded AOI, in
        # one pass. Still inside the Env() context: this is where the
        # actual pixel data gets range-requested over HTTP, not just
        # the tile headers opened above.
        mosaic, transform = merge(windows, bounds=(minlon, minlat, maxlon, maxlat))

    profile = windows[0].profile
    profile.update(
        height=mosaic.shape[1], width=mosaic.shape[2], transform=transform, driver="GTiff", count=1
    )
    for src in windows:
        src.close()

    with rasterio.open(dest, "w", **profile) as dst:
        dst.write(mosaic)

    return dest


def reproject_to_utm(src_path: Path, dst_path: Path, dst_crs) -> Path:
    """Reprojects the (EPSG:4326) DSM crop to the footprints' own local
    UTM CRS, since building_height's DTM/height methods expect a metric
    resolution parameter and metric buffer/ring distances."""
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
    """Rough proxy for how much real terrain relief (not building
    height) is present across the whole AOI: max minus min elevation in
    the DSM crop. Cheap (one array read, no DTM/height extraction), used
    as a gate before running the slower building_height pipeline below.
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
# by testing against Lomas del Centinela (a hillside neighborhood next
# to a barranca/ravine), where terrain relief was misread as building
# height, producing "heights" of hundreds of meters. A heuristic
# threshold, not independently validated against a labeled set of flat
# vs. steep AOIs: real buildings in this project's cities are not 60m
# tall (see MAX_PLAUSIBLE_HEIGHT_M below), so an AOI where the terrain
# itself already spans close to that range is treated as too likely to
# fail this way to be worth the extraction cost.
MAX_TRUSTED_TERRAIN_RELIEF_M = 25.0


def estimate_height_from_copernicus(
    footprints: gpd.GeoDataFrame,
    cache_dir: Path,
    resolution: tuple[float, float] = (30.0, 30.0),
    dtm_method: str = "from_statistics",
) -> "gpd.GeoDataFrame | None":
    """Downloads Copernicus GLO-30 for the footprints' AOI and runs it
    through building_height's own DTM + height pipeline. Returns a
    GeoDataFrame with id, roof_elevation, ground_elevation,
    building_height (30m-resolution, coarse, see this module's
    docstring), or None if no DSM tile covers this AOI.

    dtm_method: "from_statistics" (default) or "from_buildings".
    "from_buildings" is the better method on a real high-resolution DSM
    (see calibration/reference.py, and config.py's own comment on this),
    but was tested directly against GLO-30 here and failed: its default
    8m-wide footprint ring is thinner than one 30m pixel, so almost
    every building fell back to interpolation and heights came out
    negative and near-zero. "from_statistics"' much wider sliding
    window matches this DSM's actual resolution and produced a plausible
    distribution instead (tested: mean about 7m, all positive, on real
    Santo Domingo footprints).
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
    aoi = gpd.GeoSeries([footprints_utm.union_all().buffer(200)], crs=utm_crs)
    nodata = resolve_nodata(str(utm_path))

    relief = _estimate_terrain_relief_m(utm_path, nodata)
    if relief > MAX_TRUSTED_TERRAIN_RELIEF_M:
        from building_height.remote._logging import get_logger

        get_logger(__name__).warning(
            "Copernicus DSM: %.0fm of elevation relief across this AOI, above the %.0fm "
            "trusted threshold, likely real terrain (a hillside, a barranca/ravine) rather "
            "than building height. Skipping extraction for this AOI rather than risking the "
            "same failure mode found in Lomas del Centinela (heights of hundreds of meters).",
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
