"""Tests for the four-method DTM pipeline additions.

Covers: north-up orientation of TIN-interpolated DTMs (regression: they used
to be rotated 180 degrees), closed-depression masking, the moving-window
percentile of method 2, the global-DTM method 4 and its vertical offset and
download, DSM preparation, and per-pixel ``DSM - DTM``
statistics. Everything runs on small synthetic rasters, no network.
"""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import pytest
import rasterio
import shapely

from building_height import dtm, height
from building_height._geometry import tin_interpolate
from building_height._raster import read_on_grid, save_raster
from building_height.dtm._depressions import deep_depressions
from building_height.dtm import global_dtm
from building_height.dtm.global_dtm import estimate_vertical_offset
from building_height.dtm.statistics import moving_window_percentile
from building_height.preprocessing import prepare_dsm

UTM_CRS = 32619
NODATA = -9999.0


def _sloped_scene(tmp_path, size=200, slope=0.05, base=50.0, roof_height=9.0, pit=False, name="dsm.tif"):
    """Terrain rising to the north (y), one building in the south-west quarter.

    Asymmetric on purpose: a vertically/horizontally flipped DTM is wrong here.
    """
    rows, cols = size, size
    y = size - (np.arange(rows) + 0.5)  # row 0 = north edge
    ground = base + slope * np.repeat(y[:, None], cols, axis=1)
    dsm = ground.copy()
    # building occupying x in [30, 70), y in [30, 70)
    b_rows = slice(size - 70, size - 30)
    b_cols = slice(30, 70)
    dsm[b_rows, b_cols] += roof_height
    if pit:
        # 30 x 30 m, 8 m deep excavation in the north-east quarter
        dsm[20:50, 140:170] -= 8.0
    bounds = gpd.GeoSeries([shapely.geometry.box(0, 0, size, size)], crs=UTM_CRS)
    path = str(tmp_path / name)
    save_raster(path, dsm, bounds, nodata=NODATA)
    footprints = gpd.GeoDataFrame({"id": [0]}, geometry=[shapely.geometry.box(30, 30, 70, 70)], crs=UTM_CRS)
    return path, bounds, footprints, ground


def test_tin_interpolate_is_north_up():
    bounds = gpd.GeoSeries([shapely.geometry.box(0, 0, 100, 50)], crs=UTM_CRS)
    xs, ys = np.meshgrid(np.linspace(0, 100, 6), np.linspace(0, 50, 6))
    points = gpd.GeoDataFrame({"height": (xs + 10 * ys).ravel()}, geometry=gpd.points_from_xy(xs.ravel(), ys.ravel()), crs=UTM_CRS)
    grid = tin_interpolate(points, bounds, resolution=(1.0, 1.0))
    assert grid.shape == (50, 100)
    # Row 0 is the north edge (high y), column 0 the west edge (low x).
    assert grid[0, 0] == pytest.approx(0.5 + 10 * 49.5, abs=1e-6)
    assert grid[-1, -1] == pytest.approx(99.5 + 10 * 0.5, abs=1e-6)


def test_from_buildings_dtm_is_georeferenced_correctly(tmp_path):
    """Two buildings at different terrain heights: the low (south-west) one
    must end up south-west in the DTM, not rotated to the north-east."""
    size = 200
    y = size - (np.arange(size) + 0.5)
    ground = 50.0 + 0.05 * np.repeat(y[:, None], size, axis=1)
    dsm = ground.copy()
    dsm[size - 70:size - 30, 30:70] += 9.0     # south-west building, ground ~52.5
    dsm[size - 170:size - 130, 130:170] += 9.0  # north-east building, ground ~57.5
    bounds = gpd.GeoSeries([shapely.geometry.box(0, 0, size, size)], crs=UTM_CRS)
    path = str(tmp_path / "dsm.tif")
    save_raster(path, dsm, bounds, nodata=NODATA)
    footprints = gpd.GeoDataFrame(
        {"id": [0, 1]}, geometry=[shapely.geometry.box(30, 30, 70, 70), shapely.geometry.box(130, 130, 170, 170)], crs=UTM_CRS
    )
    result = dtm.from_buildings(path, footprints, resolution=(2.0, 2.0), smooth=False, max_depression_depth=None,
                                outer_buffer=10.0, inner_buffer=2.0)
    south_west = result[size // 2 - 25, 25]   # centre of the south-west footprint (row = (200-50)/2)
    north_east = result[25, size // 2 - 25]   # centre of the north-east footprint
    assert south_west == pytest.approx(52.5, abs=1.5)  # ring 5th percentile sits a bit downhill
    assert north_east == pytest.approx(57.5, abs=1.5)
    assert north_east - south_west > 3.0


def test_deep_depressions_masks_pit_but_not_open_terrain(tmp_path):
    path, bounds, footprints, ground = _sloped_scene(tmp_path, pit=True)
    dsm = read_on_grid(path, bounds, (1.0, 1.0))
    valid = np.isfinite(dsm)
    pits = deep_depressions(dsm, valid, (1.0, 1.0), max_depth=2.0)
    assert pits[25:45, 145:165].all()
    # The sloping terrain itself drains to the border: never masked.
    assert not pits[100:, :].any()
    assert pits.sum() < 30 * 30 * 1.2


def test_moving_window_percentile_matches_brute_force():
    rng = np.random.default_rng(0)
    values = rng.normal(10.0, 2.0, size=(60, 60))
    valid = rng.random((60, 60)) > 0.2
    coarse, k = moving_window_percentile(values, valid, (1.0, 1.0), window_size=21, grid_spacing=1,
                                         percentile=5, bin_width=0.01, min_valid_fraction=0.0)
    assert k == 1
    r, c = 30, 30
    window = values[r - 10:r + 11, c - 10:c + 11][valid[r - 10:r + 11, c - 10:c + 11]]
    assert coarse[r, c] == pytest.approx(np.percentile(window, 5), abs=0.15)


def test_from_statistics_ignores_excavation_and_slope(tmp_path):
    path, bounds, footprints, ground = _sloped_scene(tmp_path, pit=True)
    kwargs = dict(resolution=(1.0, 1.0), footprints=footprints.geometry, window_size=60.0, grid_spacing=4.0, smooth=False)
    clean = dtm.from_statistics(path, **kwargs)
    polluted = dtm.from_statistics(path, max_depression_depth=None, **kwargs)
    around_pit = (slice(10, 60), slice(130, 180))
    error_clean = np.abs(clean[around_pit] - ground[around_pit]).mean()
    error_polluted = np.abs(polluted[around_pit] - ground[around_pit]).mean()
    assert error_clean < 0.5
    assert error_polluted > 2 * error_clean


def test_estimate_vertical_offset_ignores_positive_tail():
    rng = np.random.default_rng(1)
    reference = np.zeros((100, 100))
    dsm = 7.0 + rng.normal(0, 0.2, size=(100, 100))
    dsm[:30] += rng.uniform(2, 15, size=(30, 100))  # cars, trees, walls
    assert estimate_vertical_offset(dsm, reference) == pytest.approx(7.0, abs=0.15)


def test_from_global_aligns_reference_to_dsm(tmp_path):
    path, bounds, footprints, ground = _sloped_scene(tmp_path)
    # "Global" DTM: same terrain at 20 m, 12 m lower (different vertical datum).
    coarse = ground[10::20, 10::20] - 12.0
    global_path = str(tmp_path / "global.tif")
    save_raster(global_path, coarse, bounds, nodata=NODATA)
    result, offset = dtm.from_global(path, resolution=(2.0, 2.0), footprints=footprints.geometry,
                                     global_dem_path=global_path, return_offset=True, resampling="bilinear")
    assert offset == pytest.approx(12.0, abs=0.3)
    truth = ground[::2, ::2]
    inner = (slice(10, 90), slice(10, 90))
    assert np.abs(result[inner] - truth[inner]).mean() < 0.5


def test_from_global_reads_pygeofeatures_with_a_margin(tmp_path, monkeypatch):
    path, bounds, footprints, ground = _sloped_scene(tmp_path)
    global_path = tmp_path / "global.tif"
    save_raster(str(global_path), ground, bounds, nodata=NODATA)
    calls = {}

    def load(aoi, cache_dir, source, margin):
        calls.update(box=aoi.total_bounds, cache_dir=cache_dir, source=source, margin=margin)
        return global_path

    monkeypatch.setattr(global_dtm.terrain, "load", load)
    dtm.from_global(path, resolution=(2.0, 2.0), vertical_offset=None, cache_dir=tmp_path)
    area = bounds.to_crs(4326).total_bounds
    assert calls["source"] == "fabdem" and calls["margin"] == 0.0 and calls["cache_dir"] == tmp_path
    np.testing.assert_allclose(calls["box"], area + [-0.005, -0.005, 0.005, 0.005], atol=1e-6)


def test_prepare_dsm_reprojects_and_averages(tmp_path):
    # 0.1 m-ish DSM in EPSG:4326 around a reference city, value = 50 + column parity noise.
    lon0, lat0, step = -69.95, 18.46, 1e-6
    array = np.full((400, 400), 50.0, dtype="float32")
    array[:, ::2] += 1.0
    src = tmp_path / "dsm4326.tif"
    transform = rasterio.transform.from_origin(lon0, lat0, step, step)
    with rasterio.open(src, "w", driver="GTiff", width=400, height=400, count=1, dtype="float32",
                       crs="EPSG:4326", transform=transform, nodata=-32767) as dst:
        dst.write(array, 1)
    out = prepare_dsm(src, tmp_path / "out.tif", resolution=1.0)
    with rasterio.open(out) as dst:
        assert dst.crs.to_epsg() == 32619
        assert dst.res == (1.0, 1.0)
        data = dst.read(1)
        interior = data[2:-2, 2:-2]
        assert np.allclose(interior[interior != dst.nodata], 50.5, atol=0.2)


def test_height_statistics_per_pixel_on_slope(tmp_path):
    path, bounds, footprints, ground = _sloped_scene(tmp_path, roof_height=9.0)
    dtm_path = str(tmp_path / "dtm.tif")
    save_raster(dtm_path, ground, bounds, nodata=NODATA)
    stats = height.height_statistics(path, dtm_path, footprints, resolution=(1.0, 1.0))
    assert list(stats.columns) == list(height.HEIGHT_STATISTICS)
    # 2 m of terrain change under the footprint, yet every pixel is 9 m tall.
    assert stats.loc[0, "height"] == pytest.approx(9.0, abs=0.2)
    assert stats.loc[0, "height_median"] == pytest.approx(9.0, abs=0.2)
    assert stats.loc[0, "ground_elevation"] == pytest.approx(52.5, abs=0.3)
    assert stats.loc[0, "n_pixels"] > 0


def test_area_of_interest_is_padded_bounding_box():
    from building_height.preprocessing import area_of_interest

    footprints = gpd.GeoDataFrame(geometry=[shapely.geometry.box(0, 0, 10, 10), shapely.geometry.box(50, 20, 60, 30)], crs=UTM_CRS)
    aoi = area_of_interest(footprints, margin=5.0, crs=UTM_CRS)
    assert len(aoi) == 1
    assert tuple(aoi.total_bounds) == (-5.0, -5.0, 65.0, 35.0)
