"""Fuses one or more calibrated per-source height estimates into a
single estimate with a real, propagated uncertainty, and flags when the
sources going into that fusion do not actually agree with each other.

Method: inverse-variance weighting. For independent, unbiased (after
calibration) estimates x_i with variance v_i, the fixed-effect combined
estimate

    x_hat = sum(x_i / v_i) / sum(1 / v_i)

is the minimum-variance unbiased linear combination (the standard result
behind inverse-variance meta-analysis), with combined variance

    var_hat = 1 / sum(1 / v_i)

That reduction in variance is real, but it is only earned when the
sources are actually consistent with each other, drawing on the same
underlying quantity with independent noise. A real case found while
testing this against a hillside informal-housing neighborhood very
different from the calibration city (Santo Domingo) showed that
assumption failing outright: GHS-BUILT-H (mean about 10.8m) and
GlobalBuildingAtlas (mean about 2.7m) disagreed by roughly 4x for the
same buildings, a difference far too large to be explained by either
source's own calibrated variance. Blindly fusing them anyway would
report a confident-looking but wrong number.

Heterogeneity test: Cochran's Q, the standard meta-analysis test for
exactly this,

    Q = sum(w_i * (x_i - x_hat)^2), w_i = 1 / v_i

which under the null hypothesis that all sources are consistent draws
around one true value follows a chi-square distribution with
(n_sources - 1) degrees of freedom. A small p-value means the sources
disagree more than their own calibrated uncertainty would predict, not
noise.

When that happens, this module does not just flag it and move on: it
switches from a fixed-effect to a random-effects combination
(DerSimonian & Laird 1986, a standard, closed-form method, not a
heavier model than the data supports), adding a between-source variance
tau^2 on top of each source's own calibrated variance before
re-weighting. This widens the reported interval to reflect the real
disagreement, rather than reporting the same overconfident interval
fixed-effect weighting would give.

This still assumes independence between sources for the Q test itself
to be a valid check (see the note on that assumption elsewhere in this
module); it does not fix a violation of independence, only catches
disagreement, which is the more common and more visible failure mode in
practice (as it was here).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy import stats

from building_height.remote.calibration.error_model import UNCALIBRATED_FALLBACK_STDERR_M, SourceErrorModel

# Two-sided normal-approximation z-score for a 90% interval. The
# approximation is reasonable once each source's error has already been
# de-biased and any implausible outliers dropped upstream (see the
# individual sources' own plausibility bounds), stated here as an
# explicit assumption, not silently baked in.
Z_90 = float(stats.norm.ppf(0.95))

# Cochran's Q p-value below this is treated as real disagreement, not
# sampling noise. 0.10, not the more common 0.05: meta-analysis practice
# generally uses a looser threshold here specifically because the test
# has low power with few sources (2 or 3, this package's usual case),
# so a stricter 0.05 would miss real heterogeneity more often than it
# should.
HETEROGENEITY_P_THRESHOLD = 0.10


@dataclass(frozen=True)
class FusedEstimate:
    """One building's fused height estimate.

    Attributes:
        height_estimate (float): Fused height in metres.
        height_stderr (float): Standard error of the fused height.
        height_ci_90_low (float): Lower bound of the 90% interval.
        height_ci_90_high (float): Upper bound of the 90% interval.
        n_sources_used (int): Number of sources with a value.
        calibration_confidence (str): Weakest confidence label among the sources used.
        sources_disagree (bool): Whether Cochran's Q flagged real disagreement.
        heterogeneity_pvalue (float | None): Cochran's Q p-value, ``None``
            with a single source.
    """

    height_estimate: float
    height_stderr: float
    height_ci_90_low: float
    height_ci_90_high: float
    n_sources_used: int
    calibration_confidence: str
    sources_disagree: bool
    heterogeneity_pvalue: float | None


def _fixed_effect(debiased: np.ndarray, variances: np.ndarray) -> tuple[float, float]:
    """Inverse-variance (fixed-effect) combination.

    Args:
        debiased (np.ndarray): De-biased source values.
        variances (np.ndarray): Per-source variances.

    Returns:
        tuple[float, float]: ``(estimate, variance)``.
    """
    weights = 1.0 / variances
    estimate = float(np.sum(debiased * weights) / np.sum(weights))
    variance = float(1.0 / np.sum(weights))
    return estimate, variance


def _cochrans_q(debiased: np.ndarray, variances: np.ndarray, fixed_effect_estimate: float) -> float:
    """Cochran's Q heterogeneity statistic.

    Args:
        debiased (np.ndarray): De-biased source values.
        variances (np.ndarray): Per-source variances.
        fixed_effect_estimate (float): Fixed-effect combined estimate.

    Returns:
        float: The Q statistic.
    """
    weights = 1.0 / variances
    return float(np.sum(weights * (debiased - fixed_effect_estimate) ** 2))


def _dersimonian_laird_tau2(q: float, variances: np.ndarray) -> float:
    """DerSimonian-Laird between-source variance, clipped at 0.

    Args:
        q (float): Cochran's Q statistic.
        variances (np.ndarray): Per-source variances.

    Returns:
        float: ``tau^2``, the spread left after each source's own variance.
    """
    weights = 1.0 / variances
    k = len(variances)
    denominator = np.sum(weights) - np.sum(weights**2) / np.sum(weights)
    if denominator <= 0:
        return 0.0
    return float(max(0.0, (q - (k - 1)) / denominator))


def fuse_building_estimate(
    raw_values: dict[str, float], error_models: dict[str, SourceErrorModel]
) -> FusedEstimate | None:
    """Fuse one building's per-source raw estimates.

    Args:
        raw_values (dict[str, float]): E.g.
            ``{"height_ghsl": 8.2, "height_public_dsm": 6.9}``; NaN values are ignored.
        error_models (dict[str, SourceErrorModel]): Fitted model per source column.

    Returns:
        FusedEstimate | None: The fused estimate, or ``None`` if no source
            had a value.
    """
    usable = {k: v for k, v in raw_values.items() if v is not None and not (isinstance(v, float) and np.isnan(v))}
    if not usable:
        return None

    debiased = []
    variances = []
    confidences = []
    for source, raw_value in usable.items():
        model = error_models.get(source)
        if model is None:
            # No calibration exists for this source in this run: still
            # usable, but with the explicit uncalibrated fallback
            # variance, not treated as if it were calibrated.
            debiased.append(raw_value)
            variances.append(UNCALIBRATED_FALLBACK_STDERR_M**2)
            confidences.append("uncalibrated_fallback")
        else:
            debiased.append(raw_value - model.bias)
            variances.append(model.variance)
            confidences.append(model.confidence)

    debiased = np.array(debiased)
    variances = np.array(variances)

    fixed_estimate, fixed_variance = _fixed_effect(debiased, variances)

    sources_disagree = False
    heterogeneity_pvalue: float | None = None
    fused_value, fused_variance = fixed_estimate, fixed_variance

    if len(usable) >= 2:
        q = _cochrans_q(debiased, variances, fixed_estimate)
        heterogeneity_pvalue = float(1.0 - stats.chi2.cdf(q, df=len(usable) - 1))
        sources_disagree = heterogeneity_pvalue < HETEROGENEITY_P_THRESHOLD
        if sources_disagree:
            tau2 = _dersimonian_laird_tau2(q, variances)
            fused_value, fused_variance = _fixed_effect(debiased, variances + tau2)

    stderr = float(np.sqrt(fused_variance))

    # The overall confidence is the weakest link, not the best one: a
    # fused estimate is only as trustworthy as its least-calibrated
    # contributing source.
    overall_confidence = min(confidences, key=lambda c: _CONFIDENCE_RANK[c])

    return FusedEstimate(
        height_estimate=fused_value,
        height_stderr=stderr,
        height_ci_90_low=fused_value - Z_90 * stderr,
        height_ci_90_high=fused_value + Z_90 * stderr,
        n_sources_used=len(usable),
        calibration_confidence=overall_confidence,
        sources_disagree=sources_disagree,
        heterogeneity_pvalue=heterogeneity_pvalue,
    )


# Highest to lowest trust. bias_rejected_inconsistent ranks below
# single_reference_city on purpose: the latter just means "not enough
# data yet", the former means "we have actual evidence this source's
# bias is context-dependent here", a stronger, more specific warning.
_CONFIDENCE_RANK = {
    "multi_city_validated": 3,
    "single_reference_city": 2,
    "bias_rejected_inconsistent": 1,
    "uncalibrated_fallback": 0,
}
_RANK_TO_CONFIDENCE = {v: k for k, v in _CONFIDENCE_RANK.items()}


def fuse_dataframe(
    sources: pd.DataFrame, source_columns: list[str], error_models: dict[str, SourceErrorModel]
) -> pd.DataFrame:
    """Vectorised fuse_building_estimate over a whole DataFrame.

    Same math as fuse_building_estimate, row for row (see tests/test_fusion.py).

    Args:
        sources (pd.DataFrame): Table with an ``id`` column plus every
            column in ``source_columns``.
        source_columns (list[str]): Source columns to fuse.
        error_models (dict[str, SourceErrorModel]): Fitted model per source column.

    Returns:
        pd.DataFrame: One row per building with ``id`` and the FusedEstimate
            fields (``calibration_confidence`` is ``"no_source_available"``
            where no source had a value).
    """
    n = len(sources)
    k = len(source_columns)

    raw = sources[source_columns].to_numpy(dtype=float)  # (n, k)

    bias = np.zeros(k)
    variance = np.zeros(k)
    source_rank = np.zeros(k, dtype=int)
    for j, col in enumerate(source_columns):
        model = error_models.get(col)
        if model is None:
            variance[j] = UNCALIBRATED_FALLBACK_STDERR_M**2
            source_rank[j] = _CONFIDENCE_RANK["uncalibrated_fallback"]
        else:
            bias[j] = model.bias
            variance[j] = model.variance
            source_rank[j] = _CONFIDENCE_RANK[model.confidence]

    valid = ~np.isnan(raw)  # (n, k)
    n_sources_used = valid.sum(axis=1)  # (n,)
    has_any = n_sources_used > 0

    # NaN-filled cells are given a harmless placeholder value (0) here:
    # their weight is forced to 0 two lines below, so they never
    # contribute to any weighted sum regardless of this placeholder,
    # this only avoids NaN * 0 = NaN silently poisoning the sums.
    debiased = np.where(valid, raw - bias[np.newaxis, :], 0.0)
    weights = np.where(valid, 1.0 / variance[np.newaxis, :], 0.0)
    sum_weights = weights.sum(axis=1)

    fixed_estimate = np.full(n, np.nan)
    fixed_variance = np.full(n, np.nan)
    fixed_estimate[has_any] = (debiased * weights).sum(axis=1)[has_any] / sum_weights[has_any]
    fixed_variance[has_any] = 1.0 / sum_weights[has_any]

    # Cochran's Q, one building per row, up to k terms per row (only the
    # valid ones contribute, via the same zeroed-out weights).
    residual = debiased - np.nan_to_num(fixed_estimate)[:, np.newaxis]
    q = (weights * residual**2).sum(axis=1)

    df = np.maximum(n_sources_used - 1, 0)
    multi = n_sources_used >= 2

    heterogeneity_pvalue = np.full(n, np.nan)
    heterogeneity_pvalue[multi] = 1.0 - stats.chi2.cdf(q[multi], df=df[multi])

    sources_disagree = np.zeros(n, dtype=bool)
    sources_disagree[multi] = heterogeneity_pvalue[multi] < HETEROGENEITY_P_THRESHOLD

    # DerSimonian-Laird tau^2, only computed (and only matters) for the
    # rows flagged above; harmless to leave at 0 everywhere else, since
    # adding 0 to every source's variance does not change the fixed-
    # effect result recomputed below.
    sum_w2 = (weights**2).sum(axis=1)
    denominator = sum_weights - np.divide(sum_w2, sum_weights, out=np.zeros(n), where=sum_weights > 0)
    tau2 = np.zeros(n)
    valid_denominator = sources_disagree & (denominator > 0)
    tau2[valid_denominator] = np.maximum(
        (q[valid_denominator] - df[valid_denominator]) / denominator[valid_denominator], 0.0
    )

    variance_re = variance[np.newaxis, :] + tau2[:, np.newaxis]
    weights_re = np.where(valid, 1.0 / variance_re, 0.0)
    sum_weights_re = weights_re.sum(axis=1)

    fused_value = fixed_estimate.copy()
    fused_variance = fixed_variance.copy()
    re_rows = sources_disagree & has_any
    fused_value[re_rows] = (debiased * weights_re).sum(axis=1)[re_rows] / sum_weights_re[re_rows]
    fused_variance[re_rows] = 1.0 / sum_weights_re[re_rows]

    stderr = np.sqrt(fused_variance)

    # Overall confidence per building: the weakest (lowest-rank) source
    # actually used, matching fuse_building_estimate's "weakest link,
    # not the best one" rule exactly.
    rank_matrix = np.where(valid, source_rank[np.newaxis, :], np.iinfo(np.int64).max)
    min_rank = rank_matrix.min(axis=1)
    confidence = np.array(
        [_RANK_TO_CONFIDENCE.get(int(r), "no_source_available") for r in min_rank], dtype=object
    )
    confidence[~has_any] = "no_source_available"

    return pd.DataFrame(
        {
            "id": sources["id"].to_numpy(),
            "height_estimate": fused_value,
            "height_stderr": stderr,
            "height_ci_90_low": fused_value - Z_90 * stderr,
            "height_ci_90_high": fused_value + Z_90 * stderr,
            "n_sources_used": n_sources_used,
            "calibration_confidence": confidence,
            "sources_disagree": sources_disagree,
            "heterogeneity_pvalue": heterogeneity_pvalue,
        }
    )
