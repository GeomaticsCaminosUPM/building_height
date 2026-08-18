"""Tests that a single failing source cannot crash the whole pipeline
run. This is the exact bug this project's own maintainer found by
inspecting _collect_sources: no source call was wrapped in a
try/except, so any network error anywhere took down the entire run,
including the other two sources that would have worked fine.
"""

from __future__ import annotations

import geopandas as gpd
import pandas as pd
from shapely.geometry import Polygon

from building_height.remote.pipeline import _run_source_safely


def _dummy_footprints(n: int = 5) -> gpd.GeoDataFrame:
    polygons = [Polygon([(i, 0), (i + 1, 0), (i + 1, 1), (i, 1)]) for i in range(n)]
    return gpd.GeoDataFrame({"id": [str(i) for i in range(n)]}, geometry=polygons, crs="EPSG:4326")


def test_a_raising_source_returns_all_nan_not_an_exception():
    footprints = _dummy_footprints()

    def _always_fails():
        raise ConnectionError("simulated network failure")

    result = _run_source_safely("height_test", footprints, _always_fails)

    assert len(result) == len(footprints)
    assert result.isna().all()
    assert result.name == "height_test"


def test_a_working_source_is_returned_reindexed_to_footprints():
    footprints = _dummy_footprints()

    def _succeeds():
        # Out of order and missing one id on purpose, to check reindexing.
        return pd.Series({"2": 5.0, "0": 3.0, "4": 7.0})

    result = _run_source_safely("height_test", footprints, _succeeds)

    assert list(result.index) == list(footprints["id"])
    assert result.loc["0"] == 3.0
    assert result.loc["2"] == 5.0
    assert result.loc["4"] == 7.0
    assert pd.isna(result.loc["1"])
    assert pd.isna(result.loc["3"])


def test_a_low_yield_source_gets_nulled_by_the_quality_gate():
    footprints = _dummy_footprints(n=20)

    def _mostly_empty():
        return pd.Series({"0": 10.0})  # 1 of 20, below the 10% threshold

    result = _run_source_safely("height_test", footprints, _mostly_empty)
    assert result.isna().all()
