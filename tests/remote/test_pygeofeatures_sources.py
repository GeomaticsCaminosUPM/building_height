"""Sampling and line preparation around the pygeofeatures downloads, on synthetic data."""

import geopandas as gpd
import polars as pl
import shapely

from building_height import _osm
from building_height.remote.sources import copernicus_dsm


def _footprints():
    boxes = [shapely.box(0.1, 0.1, 0.2, 0.2), shapely.box(1.1, 0.1, 1.2, 0.2), shapely.box(5, 5, 5.1, 5.1)]
    return gpd.GeoDataFrame({"id": ["a", "b", "c"]}, geometry=boxes, crs=4326)


def test_no_published_tile_gives_nothing(tmp_path, monkeypatch):
    def nothing(*args, **kwargs):
        raise ValueError("no raster tile covers the area")

    monkeypatch.setattr(copernicus_dsm.copernicus_dem, "download", nothing)
    assert copernicus_dsm.download_dsm(_footprints(), tmp_path) is None


def test_streets_are_lines_in_metres(monkeypatch):
    ring = shapely.Polygon([(0, 0), (0.001, 0), (0.001, 0.001)])
    line = shapely.LineString([(0, 0), (0.001, 0)])
    seen = {}

    def fake(tags, area, **kwargs):
        seen.update(tags)
        return pl.DataFrame({"geometry": [shapely.to_wkb(line), shapely.to_wkb(ring)]})

    monkeypatch.setattr(_osm, "load_features", fake)
    out = _osm.download_streets(_footprints().geometry, "drive")
    assert "residential" in seen["highway"] and "footway" not in seen["highway"]
    assert set(out.geom_type) == {"LineString"} and out.crs.is_projected
