"""Tests for the GHS-BUILT-H appropriateness gate: GBA's own covered
buildings are used as a cheap, real signal about whether this AOI's
building stock is one GHS-BUILT-H is known to handle well, instead of
always sampling it unconditionally. See pipeline.py's module docstring
for the real numbers (a hillside target neighborhood vs a reference city)
this gate is based on.
"""

from __future__ import annotations

import pandas as pd

from building_height.remote.pipeline import (
    GHSL_GATE_MIN_GBA_BUILDINGS,
    GHSL_MIN_MEDIAN_HEIGHT_M,
    _should_attempt_ghsl,
)


def test_attempts_ghsl_when_gba_coverage_is_too_sparse_to_judge():
    gba = pd.Series([5.0] * (GHSL_GATE_MIN_GBA_BUILDINGS - 1))
    assert _should_attempt_ghsl(gba) is True


def test_skips_ghsl_when_gba_shows_a_clearly_low_rise_context():
    # The real hillside target neighborhood case: GBA's own covered
    # median was about 2.5m, well below the threshold.
    gba = pd.Series([2.5] * 100)
    assert _should_attempt_ghsl(gba) is False


def test_attempts_ghsl_when_gba_shows_a_taller_building_stock():
    # The real a reference city case: GBA's own covered median was well
    # above the threshold, and GHS-BUILT-H was in fact essentially
    # unbiased there (bias 0.08m).
    gba = pd.Series([12.0] * 100)
    assert _should_attempt_ghsl(gba) is True


def test_gate_uses_median_not_mean_so_a_few_tall_outliers_do_not_flip_it():
    # Mostly short buildings with a couple of very tall outliers: the
    # mean could clear the threshold, the median should not.
    gba = pd.Series([2.0] * 90 + [80.0] * 10)
    assert gba.mean() > GHSL_MIN_MEDIAN_HEIGHT_M  # sanity check on the test data itself
    assert _should_attempt_ghsl(gba) is False


def test_gate_ignores_nan_entries_when_counting_and_judging_coverage():
    gba = pd.Series([2.5] * 100 + [float("nan")] * 50)
    assert _should_attempt_ghsl(gba) is False
