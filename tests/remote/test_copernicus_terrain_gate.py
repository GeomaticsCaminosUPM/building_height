"""Tests for the Copernicus terrain-relief gate: a cheap check on the
downloaded DSM itself, before running the slower building_height DTM/
height extraction, added after that extraction produced heights of
hundreds of meters on Lomas del Centinela's real hillside terrain (see
sources/copernicus_dsm.py's module comment on MAX_TRUSTED_TERRAIN_RELIEF_M).
"""

from __future__ import annotations

import numpy as np
import rasterio
from rasterio.transform import from_origin

from building_height.remote.sources.copernicus_dsm import (
    MAX_TRUSTED_TERRAIN_RELIEF_M,
    _estimate_terrain_relief_m,
)


def _write_flat_raster(path, elevation: float, nodata: float = -9999.0):
    array = np.full((10, 10), elevation, dtype="float32")
    transform = from_origin(0, 10, 1, 1)
    with rasterio.open(
        path, "w", driver="GTiff", height=10, width=10, count=1, dtype="float32",
        crs="EPSG:32613", transform=transform, nodata=nodata,
    ) as dst:
        dst.write(array, 1)


def _write_sloped_raster(path, low: float, high: float, nodata: float = -9999.0):
    array = np.linspace(low, high, 100, dtype="float32").reshape(10, 10)
    transform = from_origin(0, 10, 1, 1)
    with rasterio.open(
        path, "w", driver="GTiff", height=10, width=10, count=1, dtype="float32",
        crs="EPSG:32613", transform=transform, nodata=nodata,
    ) as dst:
        dst.write(array, 1)


def test_flat_terrain_has_near_zero_relief(tmp_path):
    path = tmp_path / "flat.tif"
    _write_flat_raster(path, elevation=1500.0)
    relief = _estimate_terrain_relief_m(path, nodata=-9999.0)
    assert relief < 1.0


def test_steep_terrain_exceeds_the_trusted_threshold(tmp_path):
    # Modeled on the real Lomas del Centinela case: a barranca-adjacent
    # hillside neighborhood where real elevation change was misread as
    # building height.
    path = tmp_path / "steep.tif"
    _write_sloped_raster(path, low=1500.0, high=1600.0)
    relief = _estimate_terrain_relief_m(path, nodata=-9999.0)
    assert relief > MAX_TRUSTED_TERRAIN_RELIEF_M


def test_moderate_terrain_stays_under_the_threshold(tmp_path):
    path = tmp_path / "moderate.tif"
    _write_sloped_raster(path, low=1500.0, high=1510.0)
    relief = _estimate_terrain_relief_m(path, nodata=-9999.0)
    assert relief < MAX_TRUSTED_TERRAIN_RELIEF_M


def test_nodata_pixels_are_excluded_from_the_relief_calculation(tmp_path):
    path = tmp_path / "with_nodata.tif"
    array = np.full((10, 10), 1500.0, dtype="float32")
    array[0, 0] = -9999.0  # a nodata pixel with an extreme raw value
    transform = from_origin(0, 10, 1, 1)
    with rasterio.open(
        path, "w", driver="GTiff", height=10, width=10, count=1, dtype="float32",
        crs="EPSG:32613", transform=transform, nodata=-9999.0,
    ) as dst:
        dst.write(array, 1)
    relief = _estimate_terrain_relief_m(path, nodata=-9999.0)
    assert relief < 1.0  # not thousands of meters from the nodata sentinel leaking in
