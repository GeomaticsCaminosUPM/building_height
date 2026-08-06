"""Tests for building_height.roof_gradient: steepness index and pitch classification."""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
import shapely

from building_height import roof_gradient
from building_height._raster import save_raster

UTM_CRS = 32630
SIZE = 60


def _footprint():
    footprint = shapely.geometry.box(0, 0, SIZE, SIZE)
    return gpd.GeoDataFrame({"id": [0]}, geometry=[footprint], crs=UTM_CRS)


def _save(tmp_path, array, name="dsm.tif"):
    bounds = gpd.GeoSeries([shapely.geometry.box(0, 0, SIZE, SIZE)], crs=UTM_CRS)
    path = str(tmp_path / name)
    save_raster(path, array, bounds, nodata=-9999.0)
    return path


def test_median_gradient_flat_vs_sloped(tmp_path):
    flat = np.full((SIZE, SIZE), 10.0, dtype=np.float64)
    flat_path = _save(tmp_path, flat, "flat.tif")

    x = np.arange(SIZE)
    sloped = 10.0 + 0.5 * x[np.newaxis, :] * np.ones((SIZE, 1))
    sloped_path = _save(tmp_path, sloped, "sloped.tif")

    footprints = _footprint()
    flat_grad = roof_gradient.median_gradient(flat_path, footprints.geometry, resolution=(1.0, 1.0), nodata=-9999.0)
    sloped_grad = roof_gradient.median_gradient(sloped_path, footprints.geometry, resolution=(1.0, 1.0), nodata=-9999.0)

    assert flat_grad[0] == pytest.approx(0.0, abs=1e-6)
    assert sloped_grad[0] == pytest.approx(0.5, abs=0.05)


def _parts_for(building_id, entries, crs=UTM_CRS):
    """Build a synthetic roof_parts-shaped GeoDataFrame from (direction, gradient, area) tuples."""
    rows = []
    for direction, gradient, area in entries:
        side = np.sqrt(area)
        geom = shapely.geometry.box(0, 0, side, side)
        rows.append({"building_id": building_id, "geometry": geom, "height": 10.0, "gradient": gradient, "direction": direction})
    return gpd.GeoDataFrame(pd.DataFrame(rows), geometry="geometry", crs=crs)


def test_classify_roof_direction_flat():
    parts = _parts_for("b1", [(0.0, 0.05, 100.0)])
    result = roof_gradient.classify_roof_direction(parts)
    assert result.loc["b1", "roof_type"] == "flat"
    assert result.loc["b1", "directions_deg"] == []


def test_classify_roof_direction_single_pitch():
    parts = _parts_for("b1", [(90.0, 0.5, 100.0)])
    result = roof_gradient.classify_roof_direction(parts)
    assert result.loc["b1", "roof_type"] == "single_pitch"


def test_classify_roof_direction_gable():
    parts = _parts_for("b1", [(0.0, 0.5, 100.0), (180.0, 0.5, 100.0)])
    result = roof_gradient.classify_roof_direction(parts)
    assert result.loc["b1", "roof_type"] == "gable"


def test_classify_roof_direction_complex_two_non_opposite():
    parts = _parts_for("b1", [(0.0, 0.5, 100.0), (90.0, 0.5, 100.0)])
    result = roof_gradient.classify_roof_direction(parts)
    assert result.loc["b1", "roof_type"] == "complex"


def test_classify_roof_direction_hip():
    parts = _parts_for("b1", [(0.0, 0.5, 100.0), (90.0, 0.5, 100.0), (180.0, 0.5, 100.0), (270.0, 0.5, 100.0)])
    result = roof_gradient.classify_roof_direction(parts)
    assert result.loc["b1", "roof_type"] == "hip"


def test_part_statistics_adds_area_column():
    parts = _parts_for("b1", [(0.0, 0.5, 64.0)])
    result = roof_gradient.part_statistics(parts)
    assert "area" in result.columns
    assert result.loc[0, "area"] == pytest.approx(64.0)
