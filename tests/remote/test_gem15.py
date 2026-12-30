"""Use of the GEM-15 heights in the remote pipeline."""

import geopandas as gpd
import numpy as np
import shapely

from building_height.remote import pipeline
from building_height.remote.config import PipelineConfig


def _box(x, y, width, height):
    """Box given in metres from the upper left corner of the raster."""
    return shapely.box(400000 + x, 2042000 - y - height, 400000 + x + width, 2042000 - y)


BUILDINGS = np.array([_box(20, 20, 40, 40), _box(62, 20, 25, 40), _box(100, 100, 30, 20), _box(20, 90, 20, 50)])


def _footprints():
    return gpd.GeoDataFrame({"id": list("abcd")}, geometry=list(BUILDINGS), crs=32619).to_crs(4326)


def _run(monkeypatch, tmp_path, gem, **kwargs):
    calls = []

    def copernicus(footprints, *args, **kw):
        calls.append(len(footprints))
        return None

    def heights(footprints, source, cache_dir):
        if source == "gem15" and gem is None:
            raise ValueError("no raster tile covers the area")
        assert len(footprints) == 4   # both sources get all the footprints
        return np.array(gem) if source == "gem15" else np.full(4, 4.0)

    monkeypatch.setattr(pipeline, "source_heights", heights)
    monkeypatch.setattr(pipeline, "estimate_height_from_copernicus", copernicus)
    config = PipelineConfig(use_ghsl=False, source_chunk_size=2)
    return pipeline.run(_footprints(), cache_dir=tmp_path, config=config, **kwargs), calls


def test_gem15_is_used_alone_without_a_calibration(monkeypatch, tmp_path):
    out, calls = _run(monkeypatch, tmp_path, [20.0, 10.0, 8.0, np.nan])
    assert out["height_estimate"].tolist() == [20.0, 10.0, 8.0, 4.0]
    assert out["height_gba"].tolist() == [4.0] * 4  # still reported
    assert calls == []


def test_copernicus_is_read_where_gem15_is_empty(monkeypatch, tmp_path):
    out, calls = _run(monkeypatch, tmp_path, [np.nan] * 4)
    assert out["height_estimate"].tolist() == [4.0] * 4
    assert calls == [2, 2]


def test_no_published_cell_of_gem15_leaves_the_other_sources(monkeypatch, tmp_path):
    out, _ = _run(monkeypatch, tmp_path, None)
    assert out["height_gem15"].isna().all() and out["height_estimate"].tolist() == [4.0] * 4


def test_implausible_heights_of_gba_are_dropped(monkeypatch, tmp_path):
    monkeypatch.setattr(pipeline, "source_heights", lambda f, source, cache_dir: np.array([1.0, 5.0, 400.0, np.nan]))
    out = pipeline.run(_footprints(), cache_dir=tmp_path,
                       config=PipelineConfig(use_gem15=False, use_ghsl=False, use_copernicus_dsm=False))
    assert out["height_gba"].notna().tolist() == [False, True, False, False]
