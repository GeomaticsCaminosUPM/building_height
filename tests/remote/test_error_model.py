"""Tests for the per-city error model fit, and for pool_across_reference_cities,
the mechanism that decides whether a bias measured in one city is
trusted to apply anywhere else. See error_model.py's module docstring
for the real failure (a hillside target neighborhood, GBA) that motivated
requiring 2+ agreeing cities before a bias is ever applied.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from building_height.remote.calibration.error_model import (
    MIN_BUILDINGS_TO_FIT,
    UNCALIBRATED_FALLBACK_STDERR_M,
    fit_error_model,
    pool_across_reference_cities,
)


def _make_comparison(true_heights, bias: float, noise_std: float, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    noise = rng.normal(0, noise_std, size=len(true_heights))
    estimates = true_heights + bias + noise
    return pd.DataFrame({"height_source": estimates, "height_reference": true_heights})


def test_fit_recovers_known_bias_and_variance():
    true_heights = np.random.default_rng(42).uniform(3, 20, size=200)
    comparison = _make_comparison(true_heights, bias=3.0, noise_std=1.0, seed=1)
    model = fit_error_model(comparison, "height_source", "height_reference", "test_city")

    assert model.n_reference_buildings == 200
    assert abs(model.bias - 3.0) < 0.3
    assert abs(model.variance - 1.0) < 0.5
    assert model.confidence == "single_reference_city"
    assert model.reference_cities == ("test_city",)


def test_fit_falls_back_when_too_few_buildings():
    comparison = pd.DataFrame({"height_source": [5.0, 6.0], "height_reference": [4.0, 5.0]})
    model = fit_error_model(comparison, "height_source", "height_reference", "test_city")

    assert model.n_reference_buildings < MIN_BUILDINGS_TO_FIT
    assert model.bias == 0.0
    assert model.stderr == UNCALIBRATED_FALLBACK_STDERR_M
    assert model.confidence == "uncalibrated_fallback"


def test_fit_drops_rows_with_missing_values():
    comparison = pd.DataFrame(
        {
            "height_source": [5.0] * 25 + [None] * 25,
            "height_reference": [5.0] * 25 + [5.0] * 25,
        }
    )
    model = fit_error_model(comparison, "height_source", "height_reference", "test_city")
    assert model.n_reference_buildings == 25


# --- pool_across_reference_cities: the core of the new design ---


def test_pool_with_zero_usable_cities_is_uncalibrated_fallback():
    too_few = fit_error_model(
        pd.DataFrame({"height_source": [5.0], "height_reference": [4.0]}),
        "height_source", "height_reference", "tiny_city",
    )
    pooled = pool_across_reference_cities([too_few])
    assert pooled.confidence == "uncalibrated_fallback"
    assert pooled.bias == 0.0


def test_pool_with_one_usable_city_zeroes_out_the_bias():
    # The exact real-world case this whole mechanism exists for: one
    # real reference city (a reference city) measured a real bias for GBA
    # (-4.22m), applying it elsewhere (a hillside target neighborhood)
    # made things worse. A single city's bias must never be applied on
    # its own.
    true_heights = np.random.default_rng(7).uniform(3, 20, size=200)
    comparison = _make_comparison(true_heights, bias=-4.22, noise_std=2.0, seed=7)
    reference_city = fit_error_model(comparison, "height_source", "height_reference", "reference_city")

    pooled = pool_across_reference_cities([reference_city])

    assert pooled.confidence == "single_reference_city"
    assert pooled.bias == 0.0  # not -4.22: the real bias is measured but not trusted yet
    assert pooled.variance == reference_city.variance  # variance is still used
    assert pooled.reference_cities == ("reference_city",)


def test_pool_with_two_agreeing_cities_applies_the_pooled_bias():
    true_a = np.random.default_rng(1).uniform(3, 20, size=300)
    true_b = np.random.default_rng(2).uniform(3, 20, size=300)
    # Same true bias (2.0m) in both cities, independent noise.
    city_a = fit_error_model(_make_comparison(true_a, 2.0, 1.0, seed=11), "height_source", "height_reference", "city_a")
    city_b = fit_error_model(_make_comparison(true_b, 2.0, 1.0, seed=12), "height_source", "height_reference", "city_b")

    pooled = pool_across_reference_cities([city_a, city_b])

    assert pooled.confidence == "multi_city_validated"
    assert abs(pooled.bias - 2.0) < 0.3
    assert pooled.n_reference_buildings == 600
    assert set(pooled.reference_cities) == {"city_a", "city_b"}


def test_pool_with_two_disagreeing_cities_rejects_the_bias():
    true_a = np.random.default_rng(3).uniform(3, 20, size=300)
    true_b = np.random.default_rng(4).uniform(3, 20, size=300)
    # Wildly different biases (-4m vs +6m), tight noise: a real
    # disagreement, not something sampling noise could produce.
    city_a = fit_error_model(_make_comparison(true_a, -4.0, 0.5, seed=13), "height_source", "height_reference", "city_a")
    city_b = fit_error_model(_make_comparison(true_b, 6.0, 0.5, seed=14), "height_source", "height_reference", "city_b")

    pooled = pool_across_reference_cities([city_a, city_b])

    assert pooled.confidence == "bias_rejected_inconsistent"
    assert pooled.bias == 0.0


def test_pool_ignores_cities_that_individually_had_too_few_buildings():
    true_heights = np.random.default_rng(5).uniform(3, 20, size=200)
    good_city = fit_error_model(
        _make_comparison(true_heights, 1.0, 1.0, seed=5), "height_source", "height_reference", "good_city"
    )
    too_few = fit_error_model(
        pd.DataFrame({"height_source": [5.0], "height_reference": [4.0]}),
        "height_source", "height_reference", "tiny_city",
    )

    pooled = pool_across_reference_cities([good_city, too_few])

    # Only 1 genuinely usable city, so the bias is still not applied,
    # even though 2 SourceErrorModel objects were passed in.
    assert pooled.confidence == "single_reference_city"
    assert pooled.bias == 0.0
    assert pooled.reference_cities == ("good_city",)
