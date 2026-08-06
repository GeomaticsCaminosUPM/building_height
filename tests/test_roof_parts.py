"""Tests for building_height.roof_parts: gradient-based roof segmentation."""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import pytest
import shapely

from building_height.roof_parts import roof_parts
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


def test_single_sloped_plane_stays_one_part(tmp_path):
    # A uniformly sloped roof plane: constant gradient, no discontinuity.
    x = np.arange(SIZE)
    array = 10.0 + 0.3 * x[np.newaxis, :] * np.ones((SIZE, 1))
    path = _save(tmp_path, array)

    parts = roof_parts(path, _footprint(), resolution=(1.0, 1.0), nodata=-9999.0)

    assert len(parts) == 1


def test_two_plane_roof_with_step_splits(tmp_path):
    # Two distinct flat plateaus with a sharp step between them -- a genuine
    # structural discontinuity, must be split into (at least) 2 parts.
    array = np.full((SIZE, SIZE), 10.0, dtype=np.float64)
    array[:, SIZE // 2 :] = 20.0
    path = _save(tmp_path, array)

    parts = roof_parts(path, _footprint(), resolution=(1.0, 1.0), nodata=-9999.0)

    assert len(parts) >= 2
    heights = sorted(parts["height"].tolist())
    assert heights[0] == pytest.approx(10.0, abs=1.0)
    assert heights[-1] == pytest.approx(20.0, abs=1.0)
