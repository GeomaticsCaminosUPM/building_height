"""Tests of the ground filters on a sloped scene with buildings of several sizes."""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import pytest
import shapely

from building_height import dtm, pipeline
from building_height._raster import save_raster
from building_height.dtm._ground import fill_gaps

SIZE = 240
CRS = 32632
BLOCKS = [(20, 20, 45, 40, 9.0), (80, 30, 120, 60, 15.0), (150, 100, 165, 115, 6.0), (40, 140, 90, 180, 20.0), (170, 170, 200, 210, 12.0)]
OWN = [name for name in pipeline.FILTERS if name != "bulldozer"]


@pytest.fixture(scope="module")
def scene(tmp_path_factory):
    y, x = np.mgrid[0:SIZE, 0:SIZE]
    ground = 100 + 0.04 * x + 1.5 * np.sin(y / 60)
    dsm = ground.copy()
    boxes = []
    for x0, y0, x1, y1, height in BLOCKS:
        dsm[y0:y1, x0:x1] += height
        boxes.append(shapely.box(x0, SIZE - y1, x1, SIZE - y0))
    path = str(tmp_path_factory.mktemp("scene") / "dsm.tif")
    save_raster(path, dsm, gpd.GeoSeries([shapely.box(0, 0, SIZE, SIZE)], crs=CRS), nodata=-9999.0)
    return path, ground, gpd.GeoDataFrame(geometry=boxes, crs=CRS)


@pytest.mark.parametrize("name", OWN)
@pytest.mark.parametrize("with_footprints", [True, False])
def test_filters_recover_the_ground(scene, name, with_footprints):
    path, ground, footprints = scene
    known = footprints if with_footprints else footprints.iloc[:0]
    result, points, _ = pipeline.compute_dtm(name, path, known, (1.0, 1.0))
    assert points is None
    assert result.shape == ground.shape
    assert np.abs(result - ground).mean() < 1.0
    assert np.abs(result - ground)[30:60, 80:120].mean() < 2.0  # under the 15 m building


def test_bulldozer(scene, capfd):
    pytest.importorskip("bulldozer")
    matplotlib = pytest.importorskip("matplotlib")
    path, ground, footprints = scene
    matplotlib.use("svg")
    result = dtm.from_bulldozer(path, (1.0, 1.0), footprints.geometry)
    assert matplotlib.get_backend().lower() == "svg"  # Bulldozer sets its own
    assert "Runtime" not in "".join(capfd.readouterr())
    assert np.abs(result - ground).mean() < 1.0


def test_fill_gaps_is_linear_and_needs_points():
    plane = np.add.outer(np.arange(20.0), 2 * np.arange(20.0))
    known = np.ones((20, 20), bool)
    known[5:12, 5:12] = False
    np.testing.assert_allclose(fill_gaps(plane, known), plane, atol=1e-9)
    with pytest.raises(ValueError, match="Not enough"):
        fill_gaps(plane, np.zeros((20, 20), bool))
