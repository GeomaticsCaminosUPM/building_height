"""Tests for inverse-variance fusion against known, hand-computable cases."""

from __future__ import annotations

from building_height.remote.calibration.error_model import SourceErrorModel
from building_height.remote.calibration.fusion import fuse_building_estimate


def _model(source: str, bias: float, variance: float, confidence: str = "single_reference_city") -> SourceErrorModel:
    return SourceErrorModel(
        source=source, n_reference_buildings=100, bias=bias, variance=variance,
        reference_cities=("test",), confidence=confidence,
    )


def test_single_source_passes_through_after_debiasing():
    models = {"height_a": _model("height_a", bias=2.0, variance=4.0)}
    result = fuse_building_estimate({"height_a": 10.0}, models)
    assert result is not None
    assert abs(result.height_estimate - 8.0) < 1e-9  # 10 - bias(2)
    assert abs(result.height_stderr - 2.0) < 1e-9  # sqrt(variance)
    assert result.n_sources_used == 1


def test_two_equal_variance_sources_average_and_halve_variance():
    # Textbook inverse-variance result: two independent, equally
    # uncertain, unbiased sources of the same true value average to the
    # midpoint, with half the variance of either alone.
    models = {
        "height_a": _model("height_a", bias=0.0, variance=4.0),
        "height_b": _model("height_b", bias=0.0, variance=4.0),
    }
    result = fuse_building_estimate({"height_a": 8.0, "height_b": 12.0}, models)
    assert result is not None
    assert abs(result.height_estimate - 10.0) < 1e-9
    assert abs(result.height_stderr**2 - 2.0) < 1e-9  # 1 / (1/4 + 1/4) = 2


def test_more_confident_source_dominates_when_sources_actually_agree():
    # A source with 100x smaller variance should pull the fused estimate
    # much closer to its own value than to the noisier source's, but
    # only tested here with values close enough to be genuinely
    # consistent with that stated precision, unlike the wild disagreement
    # case below, which triggers the heterogeneity correction instead.
    models = {
        "height_precise": _model("height_precise", bias=0.0, variance=0.01),
        "height_noisy": _model("height_noisy", bias=0.0, variance=100.0),
    }
    result = fuse_building_estimate({"height_precise": 10.0, "height_noisy": 10.5}, models)
    assert result is not None
    assert abs(result.height_estimate - 10.0) < 0.5
    assert result.sources_disagree is False


def test_fusion_variance_is_smaller_than_any_single_source():
    models = {
        "height_a": _model("height_a", bias=0.0, variance=9.0),
        "height_b": _model("height_b", bias=0.0, variance=16.0),
    }
    result = fuse_building_estimate({"height_a": 10.0, "height_b": 11.0}, models)
    assert result is not None
    assert result.height_stderr**2 < 9.0
    assert result.height_stderr**2 < 16.0


def test_no_sources_returns_none():
    assert fuse_building_estimate({}, {}) is None
    assert fuse_building_estimate({"height_a": float("nan")}, {}) is None


def test_uncalibrated_source_gets_fallback_confidence():
    result = fuse_building_estimate({"height_unknown": 10.0}, {})
    assert result is not None
    assert result.calibration_confidence == "uncalibrated_fallback"


def test_overall_confidence_is_the_weakest_contributing_source():
    models = {"height_a": _model("height_a", bias=0.0, variance=4.0)}
    # height_a is calibrated but with a single reference city; height_b
    # has no model at all (uncalibrated_fallback), which should win as
    # the reported overall confidence, not be hidden by the better source.
    result = fuse_building_estimate({"height_a": 10.0, "height_b": 12.0}, models)
    assert result is not None
    assert result.calibration_confidence == "uncalibrated_fallback"


def test_single_source_never_triggers_disagreement():
    # Cochran's Q needs at least 2 sources to have any degrees of
    # freedom; with one source there is nothing to disagree with.
    models = {"height_a": _model("height_a", bias=0.0, variance=4.0)}
    result = fuse_building_estimate({"height_a": 10.0}, models)
    assert result is not None
    assert result.sources_disagree is False
    assert result.heterogeneity_pvalue is None


def test_wildly_inconsistent_sources_are_flagged_and_widened():
    # A motivating real case (GHS-BUILT-H vs GlobalBuildingAtlas
    # disagreeing by roughly 4x for the same target neighborhood's
    # buildings) turned out NOT to trip this test at those sources' real
    # calibrated variances: GHSL's own Santo Domingo-calibrated stderr
    # (about 10m) is wide enough that an 8m gap is not actually
    # surprising relative to it, a real, informative finding in its own
    # right (see README.md), not a bug in this test. This test instead
    # uses two sources whose calibrated variances are both tight enough
    # that their large disagreement is genuinely inconsistent with
    # either one's own stated precision, the case this mechanism exists
    # to catch.
    models = {
        "height_a": _model("height_a", bias=0.0, variance=4.0),
        "height_b": _model("height_b", bias=0.0, variance=1.0),
    }
    result = fuse_building_estimate({"height_a": 10.8, "height_b": 2.7}, models)

    assert result is not None
    assert result.sources_disagree is True
    assert result.heterogeneity_pvalue is not None
    assert result.heterogeneity_pvalue < 0.10
    # The random-effects interval must be meaningfully wider than what a
    # naive fixed-effect combination of these same two variances would
    # give: the whole point of this mechanism is not to report that
    # falsely tight a number when the sources themselves disagree this
    # much.
    fixed_effect_variance_only = 1.0 / (1.0 / 4.0 + 1.0 / 1.0)
    assert result.height_stderr**2 > fixed_effect_variance_only * 2


def test_consistent_sources_do_not_trigger_disagreement():
    models = {
        "height_a": _model("height_a", bias=0.0, variance=4.0),
        "height_b": _model("height_b", bias=0.0, variance=4.0),
    }
    result = fuse_building_estimate({"height_a": 10.0, "height_b": 10.5}, models)
    assert result is not None
    assert result.sources_disagree is False
