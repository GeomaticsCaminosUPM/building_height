"""Checks that fuse_dataframe's vectorized numpy implementation matches
fuse_building_estimate's per-building implementation exactly, row for
row, not just that it runs faster. fuse_building_estimate is the
simpler, more obviously-correct implementation (tested directly in
test_fusion.py); fuse_dataframe reimplements the same math for speed,
and correctness here means "produces identical output to the reference
implementation", checked directly rather than assumed.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from building_height.remote.calibration.error_model import SourceErrorModel
from building_height.remote.calibration.fusion import fuse_building_estimate, fuse_dataframe

SOURCE_COLUMNS = ["height_a", "height_b", "height_c"]


def _model(source: str, bias: float, variance: float, confidence: str = "single_reference_city") -> SourceErrorModel:
    n = {"multi_city_validated": 100, "single_reference_city": 100, "uncalibrated_fallback": 5}[confidence]
    return SourceErrorModel(
        source=source, n_reference_buildings=n, bias=bias, variance=variance, reference_cities=("test",)
    )


def _assert_matches_row_by_row(sources: pd.DataFrame, models: dict[str, SourceErrorModel]) -> None:
    vectorized = fuse_dataframe(sources, SOURCE_COLUMNS, models)

    for i, row in sources.iterrows():
        raw_values = {c: row[c] for c in SOURCE_COLUMNS if pd.notna(row[c])}
        expected = fuse_building_estimate(raw_values, models)
        actual = vectorized.iloc[i]

        if expected is None:
            assert actual["n_sources_used"] == 0
            assert math.isnan(actual["height_estimate"])
            assert actual["calibration_confidence"] == "no_source_available"
            continue

        assert actual["n_sources_used"] == expected.n_sources_used, f"row {i}"
        assert math.isclose(actual["height_estimate"], expected.height_estimate, rel_tol=1e-9), f"row {i}"
        assert math.isclose(actual["height_stderr"], expected.height_stderr, rel_tol=1e-9), f"row {i}"
        assert actual["calibration_confidence"] == expected.calibration_confidence, f"row {i}"
        assert bool(actual["sources_disagree"]) == expected.sources_disagree, f"row {i}"
        if expected.heterogeneity_pvalue is None:
            assert math.isnan(actual["heterogeneity_pvalue"]), f"row {i}"
        else:
            assert math.isclose(actual["heterogeneity_pvalue"], expected.heterogeneity_pvalue, rel_tol=1e-9), f"row {i}"


def test_matches_reference_implementation_on_mixed_realistic_data():
    models = {
        "height_a": _model("height_a", bias=0.5, variance=4.0),
        "height_b": _model("height_b", bias=-1.0, variance=9.0),
        "height_c": _model("height_c", bias=0.0, variance=1.0, confidence="multi_city_validated"),
    }
    sources = pd.DataFrame(
        {
            "id": ["b0", "b1", "b2", "b3", "b4", "b5"],
            "height_a": [10.0, np.nan, 8.0, 10.8, np.nan, np.nan],
            "height_b": [10.5, 12.0, np.nan, 2.7, np.nan, np.nan],
            "height_c": [9.8, np.nan, 8.5, np.nan, np.nan, 5.0],
        }
    )
    _assert_matches_row_by_row(sources, models)


def test_matches_reference_implementation_with_an_uncalibrated_source():
    # height_c has no entry in models at all, exercising the
    # uncalibrated-fallback path in both implementations.
    models = {
        "height_a": _model("height_a", bias=0.0, variance=4.0),
        "height_b": _model("height_b", bias=0.0, variance=4.0),
    }
    sources = pd.DataFrame(
        {
            "id": ["b0", "b1"],
            "height_a": [10.0, 10.0],
            "height_b": [10.5, np.nan],
            "height_c": [11.0, 11.0],
        }
    )
    _assert_matches_row_by_row(sources, models)


def test_matches_reference_implementation_with_no_sources_at_all_for_some_rows():
    models = {"height_a": _model("height_a", bias=0.0, variance=4.0)}
    sources = pd.DataFrame(
        {
            "id": ["b0", "b1"],
            "height_a": [10.0, np.nan],
            "height_b": [np.nan, np.nan],
            "height_c": [np.nan, np.nan],
        }
    )
    _assert_matches_row_by_row(sources, models)


def test_output_row_order_matches_input_row_order():
    models = {"height_a": _model("height_a", bias=0.0, variance=4.0)}
    sources = pd.DataFrame(
        {
            "id": ["zz", "aa", "mm"],
            "height_a": [10.0, 20.0, 30.0],
            "height_b": [np.nan, np.nan, np.nan],
            "height_c": [np.nan, np.nan, np.nan],
        }
    )
    result = fuse_dataframe(sources, SOURCE_COLUMNS, models)
    assert list(result["id"]) == ["zz", "aa", "mm"]
    assert list(result["height_estimate"]) == [10.0, 20.0, 30.0]
