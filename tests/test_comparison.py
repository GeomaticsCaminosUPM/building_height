"""Tests of the comparison of surfaces and grounds, its errors, chart and map."""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
import shapely

from building_height import comparison, validation
from building_height._raster import save_raster

SIZE = 300
CRS = 32632


@pytest.fixture
def rasters(tmp_path):
    ground = np.full((SIZE, SIZE), 50.0)
    boxes, heights = [], []
    dsm = ground.copy()
    for i, x0 in enumerate(range(30, 270, 60)):
        dsm[120:150, x0:x0 + 30] += 6.0 + 3 * i
        boxes.append(shapely.box(x0, SIZE - 150, x0 + 30, SIZE - 120))
        heights.append(6.0 + 3 * i)
    bounds = gpd.GeoSeries([shapely.box(0, 0, SIZE, SIZE)], crs=CRS)
    paths = {name: tmp_path / f"{name}.tif" for name in ("fine", "coarse", "ground")}
    save_raster(str(paths["fine"]), dsm, bounds, nodata=-9999.0)
    save_raster(str(paths["coarse"]), dsm.reshape(20, 15, 20, 15).mean(axis=(1, 3)), bounds, nodata=-9999.0)
    save_raster(str(paths["ground"]), ground + 2.0, bounds, nodata=-9999.0)
    return paths, gpd.GeoDataFrame(geometry=boxes, crs=CRS, index=[10, 11, 12, 13]), pd.Series(heights, index=[10, 11, 12, 13])


def test_compare_fine_and_coarse(rasters, tmp_path):
    paths, footprints, reference = rasters
    surfaces = {
        "Fine": comparison.Surface(paths["fine"], {"Official": paths["ground"]}, align=True),
        "Coarse": comparison.Surface(paths["coarse"], {"Official": paths["ground"]}),
    }
    result = comparison.compare(surfaces, footprints, tmp_path / "out", methods=("statistics", "unknown"))
    assert set(result.heights.columns) == {(s, g) for s in surfaces for g in ("Official", "statistics")}
    assert set(result.failed) == {("Fine", "unknown"), ("Coarse", "unknown")}
    assert list(result.heights.index) == list(footprints.index)
    np.testing.assert_allclose(result.heights[("Fine", "Official")], reference, atol=0.3)  # the 2 m shift is removed
    np.testing.assert_allclose(result.heights[("Fine", "statistics")], reference, atol=0.3)
    assert result.heights[("Coarse", "statistics")].corr(reference) > 0.95
    assert all(path.exists() for path in result.ground_paths.values())


def test_ground_errors(rasters):
    paths, footprints, _ = rasters
    errors = comparison.ground_errors({"same": paths["ground"], "surface": paths["fine"]}, paths["ground"], footprints)
    assert errors["same"] == 0
    assert errors["surface"] == pytest.approx(8.5, abs=0.3)  # mean height 10.5 m, less the 2 m shift


def test_height_errors_ignores_missing_values():
    heights = pd.DataFrame({"a": [3.0, 8.0, np.nan], "b": [3.0, 6.0, 9.0]})
    errors = validation.height_errors(heights, pd.Series([3.0, 4.0, 9.0]), tolerance=3.0)
    assert errors.loc["a", "n"] == 2
    assert errors.loc["a", "mae"] == errors.loc["a", "bias"] == 2.0
    assert errors.loc["a", "within"] == 0.5
    assert errors.loc["b", "within"] == 1.0


def test_chart_and_map(rasters):
    pytest.importorskip("fancymaps")
    matplotlib = pytest.importorskip("matplotlib")
    matplotlib.use("Agg")
    from building_height import visualization as vis

    paths, footprints, reference = rasters
    heights = pd.DataFrame({("S", "a"): reference + 1, ("S", "b"): reference - 2, ("T", "a"): reference})
    datasets = pd.DataFrame({"D": reference.where(reference > 7)})
    errors, others = validation.height_errors(heights, reference), validation.height_errors(datasets, reference)
    ax = vis.ground_dots(errors, others)
    assert [t.get_text() for t in ax.get_yticklabels()] == ["b", "a"]  # the best at the top
    assert [t.get_text() for t in ax.get_legend().get_texts()] == ["S", "T", "D (n = 3)"]
    assert len(vis.error_dots(others).axes) == 3
    assert "n = 3" in vis.height_scatter(datasets, reference).axes[0].get_title(loc="left")

    ax = vis.same_buildings_dots(datasets.assign(E=reference + 1), reference, ["D"])
    assert [t.get_text() for t in ax.get_yticklabels()] == ["D  (n = 3)"]
    assert [t.get_text() for t in ax.get_legend().get_texts()] == ["E", "D"]

    middle = gpd.GeoSeries([shapely.LineString([(5, SIZE - 135), (SIZE - 5, SIZE - 135)])], crs=CRS)
    ax = vis.height_profile(middle, {"Fine": (paths["fine"], paths["ground"])}, footprints, datasets)
    assert ax.lines[0].get_ydata().max() == pytest.approx(reference.max() - 2, abs=0.1)  # the ground file is 2 m too high
    assert len(ax.lines) == 1 + 3  # one step per building with a value

    html = vis.method_map(footprints, heights, reference, "Truth").to_html()
    assert "Error, S, a" in html
    assert "Truth" in html
