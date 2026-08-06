"""Tests for building_height.surroundings.from_local_terrain: plane-fit slope/bearing."""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import pytest
import shapely

from building_height.surroundings import from_local_terrain
from building_height._raster import save_raster

UTM_CRS = 32630
SIZE = 100


def _save_sloped_dsm(tmp_path, slope=0.2):
    """Terrain rising toward +x (east): z = 10 + slope * x. Steepest ascent points east (bearing 90)."""
    x = np.arange(SIZE)
    array = 10.0 + slope * x[np.newaxis, :] * np.ones((SIZE, 1))
    bounds = gpd.GeoSeries([shapely.geometry.box(0, 0, SIZE, SIZE)], crs=UTM_CRS)
    path = str(tmp_path / "dsm.tif")
    save_raster(path, array, bounds, nodata=-9999.0)
    return path


def test_from_local_terrain_recovers_slope_and_bearing(tmp_path):
    slope = 0.2
    path = _save_sloped_dsm(tmp_path, slope=slope)

    # A small footprint in the middle of the sloped terrain, away from edges.
    footprint = shapely.geometry.box(45, 45, 55, 55)
    footprints = gpd.GeoDataFrame({"id": [0]}, geometry=[footprint], crs=UTM_CRS)

    result = from_local_terrain(path, footprints, resolution=(1.0, 1.0), ring_buffer=15.0, exclude_buffer=1.0, nodata=-9999.0)

    assert result.loc[0, "gradient"] == pytest.approx(slope, abs=0.03)
    # Elevation increases with +x (east) -> steepest ascent bearing ~= 90 degrees.
    assert result.loc[0, "direction"] == pytest.approx(90.0, abs=10.0)


def test_from_local_terrain_flat_terrain_near_zero_gradient(tmp_path):
    array = np.full((SIZE, SIZE), 5.0, dtype=np.float64)
    bounds = gpd.GeoSeries([shapely.geometry.box(0, 0, SIZE, SIZE)], crs=UTM_CRS)
    path = str(tmp_path / "flat.tif")
    save_raster(path, array, bounds, nodata=-9999.0)

    footprint = shapely.geometry.box(45, 45, 55, 55)
    footprints = gpd.GeoDataFrame({"id": [0]}, geometry=[footprint], crs=UTM_CRS)

    result = from_local_terrain(path, footprints, resolution=(1.0, 1.0), ring_buffer=15.0, exclude_buffer=1.0, nodata=-9999.0)

    assert result.loc[0, "gradient"] == pytest.approx(0.0, abs=1e-6)
