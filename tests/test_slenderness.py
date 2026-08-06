"""Tests for building_height.slenderness: height / footprint-bbox aspect ratio."""

from __future__ import annotations

import geopandas as gpd
import pytest
import shapely

from building_height.slenderness import slenderness

UTM_CRS = 32630


def test_slenderness_matches_height_over_longer_side():
    # A 10 x 30 m rectangle: longer side a = 30.
    footprint = shapely.geometry.box(0, 0, 10, 30)
    building_height = 60.0
    footprints = gpd.GeoDataFrame(
        {"id": [0], "building_height": [building_height]}, geometry=[footprint], crs=UTM_CRS
    )

    result = slenderness(footprints)

    assert result[0] == pytest.approx(building_height / 30.0, rel=1e-3)


def test_slenderness_custom_height_column():
    footprint = shapely.geometry.box(0, 0, 5, 20)
    footprints = gpd.GeoDataFrame({"id": [0], "h": [40.0]}, geometry=[footprint], crs=UTM_CRS)

    result = slenderness(footprints, height_column="h")

    assert result[0] == pytest.approx(40.0 / 20.0, rel=1e-3)
