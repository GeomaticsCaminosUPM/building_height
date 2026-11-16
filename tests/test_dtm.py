"""Tests for building_height.dtm: from_statistics and from_buildings terrain extraction."""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import pytest
import shapely

from building_height import dtm
from building_height._raster import save_raster

UTM_CRS = 32630


def _make_dsm(tmp_path, size=200, ground=10.0, roof=25.0, name="dsm.tif"):
    """Flat ground with a raised square 'building' in the middle third."""
    array = np.full((size, size), ground, dtype=np.float64)
    lo, hi = size // 3, 2 * size // 3
    array[lo:hi, lo:hi] = roof

    bounds = gpd.GeoSeries([shapely.geometry.box(0, 0, size, size)], crs=UTM_CRS)
    path = str(tmp_path / name)
    save_raster(path, array, bounds, nodata=-9999.0)

    # footprint matching the raised region: rows lo:hi -> y in [size-hi, size-lo]
    fx0, fx1 = lo, hi
    fy0, fy1 = size - hi, size - lo
    footprint = shapely.geometry.box(fx0, fy0, fx1, fy1)
    footprints = gpd.GeoDataFrame({"id": [0]}, geometry=[footprint], crs=UTM_CRS)
    return path, bounds, footprints, ground, roof, size


def test_from_statistics_recovers_ground_elevation(tmp_path):
    path, bounds, footprints, ground, roof, size = _make_dsm(tmp_path)

    result = dtm.from_statistics(
        path,
        resolution=(2.0, 2.0),
        footprints=footprints.geometry,
        smooth=False,
        window_size=40.0,
        grid_spacing=4.0,
    )

    valid = result[result != -9999.0]
    valid = valid[~np.isnan(valid)]
    assert len(valid) > 0
    # Away from the building the DTM should closely track the true ground level.
    assert np.median(valid) == pytest.approx(ground, abs=1.0)


def test_from_statistics_footprint_exclusion_matters(tmp_path):
    """Without footprint exclusion, ground-chunk percentiles under/near the
    building get contaminated by roof pixels and read too high."""
    path, bounds, footprints, ground, roof, size = _make_dsm(tmp_path)

    with_fp = dtm.from_statistics(
        path, resolution=(2.0, 2.0), footprints=footprints.geometry,
        smooth=False, window_size=40.0, grid_spacing=4.0,
    )
    without_fp = dtm.from_statistics(
        path, resolution=(2.0, 2.0), footprints=None,
        smooth=False, window_size=40.0, grid_spacing=4.0,
    )

    def center_value(arr):
        h, w = arr.shape
        return arr[h // 2, w // 2]

    with_center = center_value(with_fp)
    without_center = center_value(without_fp)

    # Excluding the footprint keeps the DTM under the building close to true
    # ground; without exclusion it gets pulled up toward the roof elevation.
    assert abs(with_center - ground) < abs(without_center - ground)


def test_from_buildings_requires_footprints(tmp_path):
    path, bounds, footprints, ground, roof, size = _make_dsm(tmp_path)

    with pytest.raises(ValueError):
        dtm.from_buildings(path, footprints=None)

    empty = footprints.iloc[0:0]
    with pytest.raises(ValueError):
        dtm.from_buildings(path, footprints=empty)


def test_from_buildings_stamps_ring_ground_elevation(tmp_path):
    path, bounds, footprints, ground, roof, size = _make_dsm(tmp_path)

    result = dtm.from_buildings(
        path, footprints, resolution=(2.0, 2.0), smooth=False,
        outer_buffer=10.0, inner_buffer=2.0,
    )

    # Pixel under the middle of the building's footprint should be stamped
    # with the ring-sampled ground elevation, not any roof contamination.
    h, w = result.shape
    center_value = result[h // 2, w // 2]
    assert center_value == pytest.approx(ground, abs=1.0)
