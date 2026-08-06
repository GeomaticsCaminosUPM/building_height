"""Tests for building_height.height: roof/ground elevation and building_height."""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import pytest
import shapely

from building_height import height
from building_height._raster import save_raster

UTM_CRS = 32630


def _make_dsm_dtm(tmp_path, ground=10.0, roof=25.0, size=100):
    """A DSM with a raised roof over [40,60)x[40,60) and a flat DTM at `ground`."""
    dsm = np.full((size, size), ground, dtype=np.float64)
    dsm[40:60, 40:60] = roof
    dtm = np.full((size, size), ground, dtype=np.float64)

    bounds = gpd.GeoSeries([shapely.geometry.box(0, 0, size, size)], crs=UTM_CRS)
    dsm_path = str(tmp_path / "dsm.tif")
    dtm_path = str(tmp_path / "dtm.tif")
    save_raster(dsm_path, dsm, bounds, nodata=-9999.0)
    save_raster(dtm_path, dtm, bounds, nodata=-9999.0)

    # rows 40:60 -> y in [size-60, size-40)
    footprint = shapely.geometry.box(40, size - 60, 60, size - 40)
    footprints = gpd.GeoDataFrame({"id": [0]}, geometry=[footprint], crs=UTM_CRS)
    return dsm_path, dtm_path, footprints


def test_building_height_matches_known_difference(tmp_path):
    ground, roof = 10.0, 25.0
    dsm_path, dtm_path, footprints = _make_dsm_dtm(tmp_path, ground=ground, roof=roof)

    result = height.building_height(dsm_path, dtm_path, footprints, resolution=(1.0, 1.0), nodata=-9999.0)

    assert result.loc[0, "roof_elevation"] == pytest.approx(roof, abs=0.5)
    assert result.loc[0, "ground_elevation"] == pytest.approx(ground, abs=0.5)
    assert result.loc[0, "building_height"] == pytest.approx(roof - ground, abs=1.0)


def test_building_height_nulls_negative_by_default(tmp_path):
    # DSM roof lower than DTM ground under the footprint -> negative height.
    ground, roof = 10.0, 5.0
    dsm_path, dtm_path, footprints = _make_dsm_dtm(tmp_path, ground=ground, roof=roof)

    with pytest.warns(UserWarning, match="implausible"):
        result = height.building_height(dsm_path, dtm_path, footprints, resolution=(1.0, 1.0), nodata=-9999.0)

    assert np.isnan(result.loc[0, "building_height"])


def test_building_height_min_height_none_preserves_negative(tmp_path):
    ground, roof = 10.0, 5.0
    dsm_path, dtm_path, footprints = _make_dsm_dtm(tmp_path, ground=ground, roof=roof)

    result = height.building_height(
        dsm_path, dtm_path, footprints, resolution=(1.0, 1.0), nodata=-9999.0, min_height=None
    )

    assert result.loc[0, "building_height"] == pytest.approx(roof - ground, abs=1.0)
    assert result.loc[0, "building_height"] < 0


def test_roof_elevation_and_ground_elevation_standalone(tmp_path):
    ground, roof = 10.0, 25.0
    dsm_path, dtm_path, footprints = _make_dsm_dtm(tmp_path, ground=ground, roof=roof)

    roof_vals = height.roof_elevation(dsm_path, footprints.geometry, resolution=(1.0, 1.0), nodata=-9999.0)
    ground_vals = height.ground_elevation(dtm_path, footprints.geometry, resolution=(1.0, 1.0), nodata=-9999.0)

    assert roof_vals[0] == pytest.approx(roof, abs=0.5)
    assert ground_vals[0] == pytest.approx(ground, abs=0.5)
