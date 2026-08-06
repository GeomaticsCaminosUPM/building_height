"""Tests for building_height._raster: save/read round-trip, nodata resolution, sampling."""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import pytest
import rasterio as rio
import shapely

from building_height._raster import resolve_nodata, sample_raster, save_raster


def test_save_raster_round_trip(tmp_path):
    array = np.arange(20 * 30, dtype=np.float64).reshape(20, 30)
    bounds = gpd.GeoSeries([shapely.geometry.box(0, 0, 30, 20)], crs=32630)
    path = str(tmp_path / "out.tif")

    save_raster(path, array, bounds, nodata=-1.0)

    with rio.open(path) as src:
        read_back = src.read(1)
        assert src.nodata == -1.0
        assert src.crs.to_epsg() == 32630
        assert src.width == 30
        assert src.height == 20

    np.testing.assert_array_equal(read_back, array)


def test_resolve_nodata_explicit_wins(tmp_path):
    array = np.full((5, 5), 1.0)
    bounds = gpd.GeoSeries([shapely.geometry.box(0, 0, 5, 5)], crs=32630)
    path = str(tmp_path / "r.tif")
    save_raster(path, array, bounds, nodata=-9999.0)

    assert resolve_nodata(path, nodata=-42.0) == -42.0


def test_resolve_nodata_from_metadata(tmp_path):
    array = np.full((5, 5), 1.0)
    bounds = gpd.GeoSeries([shapely.geometry.box(0, 0, 5, 5)], crs=32630)
    path = str(tmp_path / "r.tif")
    save_raster(path, array, bounds, nodata=-9999.0)

    assert resolve_nodata(path) == -9999.0


def test_resolve_nodata_inferred_with_warning(tmp_path):
    # No nodata written to metadata, but a very negative sentinel value present.
    array = np.full((10, 10), 5.0)
    array[0, 0] = -12345.0
    bounds = gpd.GeoSeries([shapely.geometry.box(0, 0, 10, 10)], crs=32630)
    path = str(tmp_path / "r.tif")
    save_raster(path, array, bounds, nodata=None)

    with pytest.warns(UserWarning, match="inferred"):
        result = resolve_nodata(path)
    assert result == -12345.0


def test_resolve_nodata_inferred_nan_with_warning(tmp_path):
    array = np.full((10, 10), 5.0)
    array[0, 0] = np.nan
    bounds = gpd.GeoSeries([shapely.geometry.box(0, 0, 10, 10)], crs=32630)
    path = str(tmp_path / "r.tif")
    save_raster(path, array, bounds, nodata=None)

    with pytest.warns(UserWarning, match="inferred"):
        result = resolve_nodata(path)
    assert np.isnan(result)


def test_resolve_nodata_no_sentinel_no_warning(tmp_path, recwarn):
    array = np.full((10, 10), 5.0)
    bounds = gpd.GeoSeries([shapely.geometry.box(0, 0, 10, 10)], crs=32630)
    path = str(tmp_path / "r.tif")
    save_raster(path, array, bounds, nodata=None)

    result = resolve_nodata(path)
    assert np.isnan(result)
    assert len(recwarn) == 0


def test_sample_raster_basic_correctness(tmp_path):
    array = np.full((20, 20), 3.0)
    array[5:15, 5:15] = 9.0
    bounds = gpd.GeoSeries([shapely.geometry.box(0, 0, 20, 20)], crs=32630)
    path = str(tmp_path / "r.tif")
    save_raster(path, array, bounds, nodata=-9999.0)

    # Geometry matching the raised region (rows 5:15 -> y in [5,15]).
    geom = gpd.GeoSeries([shapely.geometry.box(5, 5, 15, 15)], crs=32630)
    result = sample_raster(path, geom, nodata=np.nan, function=lambda px: float(np.nanmean(px)))
    assert result.iloc[0] == pytest.approx(9.0, abs=0.5)

    geom_ground = gpd.GeoSeries([shapely.geometry.box(0, 0, 4, 4)], crs=32630)
    result_ground = sample_raster(path, geom_ground, nodata=np.nan, function=lambda px: float(np.nanmean(px)))
    assert result_ground.iloc[0] == pytest.approx(3.0, abs=0.5)
