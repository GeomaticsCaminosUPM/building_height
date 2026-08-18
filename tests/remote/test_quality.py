"""Tests for the automatic per-source quality gate."""

from __future__ import annotations

import numpy as np
import pandas as pd

from building_height.remote.quality import MIN_YIELD_FRACTION, assess_source_yield


def test_high_yield_source_passes_through_unchanged():
    values = pd.Series([1.0, 2.0, 3.0, 4.0, np.nan], index=["a", "b", "c", "d", "e"])
    result = assess_source_yield(values, "test_source")
    pd.testing.assert_series_equal(result, values, check_names=False)


def test_low_yield_source_is_nulled_out():
    # 1 of 20 valid, well below the default 10% threshold.
    values = pd.Series([5.0] + [np.nan] * 19)
    result = assess_source_yield(values, "test_source")
    assert result.isna().all()
    assert len(result) == len(values)


def test_yield_exactly_at_threshold_passes():
    n = 20
    n_valid = int(n * MIN_YIELD_FRACTION)
    values = pd.Series([1.0] * n_valid + [np.nan] * (n - n_valid))
    result = assess_source_yield(values, "test_source")
    assert result.notna().sum() == n_valid


def test_empty_series_is_nulled_out_not_crashed():
    values = pd.Series([], dtype=float)
    result = assess_source_yield(values, "test_source")
    assert len(result) == 0
