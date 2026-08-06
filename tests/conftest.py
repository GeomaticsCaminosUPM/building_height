"""Shared pytest fixtures: synthetic DSM rasters and footprint GeoDataFrames.

All synthetic data is built directly in a projected metric CRS (UTM 30N,
EPSG:32630) so that raster resolution and buffer distances are plainly
metres, with no real OSM/network access and no dependency on example data.
"""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import pytest
import shapely

from building_height._raster import save_raster

UTM_CRS = 32630
# Arbitrary origin far from (0, 0) so bounds look like real UTM coordinates.
ORIGIN_X = 500_000.0
ORIGIN_Y = 4_500_000.0


@pytest.fixture
def utm_crs():
    return UTM_CRS


@pytest.fixture
def synthetic_dsm(tmp_path):
    """Build a small flat-ground DSM with one raised rectangular "building".

    Grid: 100x100 pixels at 1 m resolution, ground at elevation 10.0, and a
    building footprint (in pixel coords x:[40,60), y:[40,60)) raised to 25.0
    (i.e. height 15.0 above ground). Returns (dsm_path, bounds, footprint_gdf).
    """
    size = 100
    ground = 10.0
    roof = 25.0

    array = np.full((size, size), ground, dtype=np.float64)
    array[40:60, 40:60] = roof

    minx, miny = ORIGIN_X, ORIGIN_Y
    maxx, maxy = ORIGIN_X + size, ORIGIN_Y + size
    bounds = gpd.GeoSeries([shapely.geometry.box(minx, miny, maxx, maxy)], crs=UTM_CRS)

    dsm_path = str(tmp_path / "dsm.tif")
    save_raster(dsm_path, array, bounds, nodata=-9999.0)

    # Footprint polygon in real-world coords matching the raised pixels.
    # Raster row 0 is at the top (maxy); rows 40:60 in array correspond to
    # y in [maxy - 60, maxy - 40) = [miny+40, miny+60).
    fx0, fx1 = minx + 40, minx + 60
    fy0, fy1 = miny + 40, miny + 60
    footprint = shapely.geometry.box(fx0, fy0, fx1, fy1)
    footprints = gpd.GeoDataFrame({"id": [0]}, geometry=[footprint], crs=UTM_CRS)

    return {
        "dsm_path": dsm_path,
        "bounds": bounds,
        "footprints": footprints,
        "ground": ground,
        "roof": roof,
        "size": size,
    }


@pytest.fixture
def flat_ground_dsm(tmp_path):
    """A DSM that is uniformly flat ground with no building, for baseline tests."""
    size = 60
    ground = 5.0
    array = np.full((size, size), ground, dtype=np.float64)

    minx, miny = ORIGIN_X, ORIGIN_Y
    maxx, maxy = ORIGIN_X + size, ORIGIN_Y + size
    bounds = gpd.GeoSeries([shapely.geometry.box(minx, miny, maxx, maxy)], crs=UTM_CRS)

    dsm_path = str(tmp_path / "flat_dsm.tif")
    save_raster(dsm_path, array, bounds, nodata=-9999.0)
    return {"dsm_path": dsm_path, "bounds": bounds, "ground": ground, "size": size}
