"""Fits a real, per-source error model from a reference-tier comparison,
and pools per-city fits into a single model, applying a bias correction
only when it is confirmed to actually transfer across reference cities.

For each public/global source, fit_error_model compares its estimate
against height_reference (see reference.py) building by building in one
reference city, wherever both exist, and computes the actual observed
bias and variance of (estimate - true), not a number taken from a paper.

pool_across_reference_cities is the more important function, added after
a real, concrete failure: applying Santo Domingo's measured GlobalBuildingAtlas
bias (-4.22m, i.e. GBA under-estimates there) to Lomas del Centinela, a
structurally different neighborhood (Mexican hillside informal housing
vs Caribbean urban Santo Domingo), made that estimate worse, not better
(mean height rose from about 4.5m to about 8.7m, moving further from the
roughly 2.5-3m this neighborhood is independently known to be). GBA's own
publication documents its error as varying by continent (RMSE 1.5-8.9m),
so this was not a surprising failure in hindsight, a single city's bias
is not necessarily a property of the data source, it can just as easily
be a property of that one city.

The rule this module now enforces: a source's bias is only ever applied
if it has been measured in at least 2 reference cities and those
measurements agree (a heterogeneity test, not a vibe check, see
pool_across_reference_cities). With only one reference city (the current
state of this project), every source's bias is left at 0, i.e. every
source's raw value is used as-is, with a real, unshrunk, uncertainty
width, rather than "corrected" by an unvalidated single-city number.

Deliberately flat per city (a single bias and variance, not a
regression against covariates like footprint area or terrain slope):
with as few reference cities as this project currently has, fitting a
model with more parameters risks fitting noise, not a real effect.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy import stats


@dataclass(frozen=True)
class SourceErrorModel:
    """A single source's calibrated error statistics, ready to use in
    fusion.py.

    Attributes:
        source: column name this model was fit for (e.g. "height_ghsl").
        n_reference_buildings: how many buildings the fit is based on,
            summed across every reference city that contributed. A
            real, inspectable sample size, not hidden.
        bias: mean(estimate - true), already gated by
            pool_across_reference_cities: 0.0 unless confirmed
            consistent across 2+ reference cities. Never a single,
            unvalidated city's number.
        variance: variance of (estimate - true). Used for this source's
            weight in fusion.py regardless of whether bias was
            validated, a source's noise level is informative on its
            own even when its direction of bias is not trusted yet.
        reference_cities: which cities' comparisons went into this
            model, carried through so a user can judge how much to
            trust it.
        confidence: a plain, inspectable label, not just a number that
            looks more certain than the data supports:
            - "multi_city_validated": 2+ reference cities measured this
              source's bias and agreed (see pool_across_reference_cities),
              bias is applied.
            - "single_reference_city": exactly 1 reference city exists
              for this source. Its variance is used, but its bias is
              NOT applied (kept at 0.0): a single city's bias is real
              data but not validated as something that transfers.
            - "bias_rejected_inconsistent": 2+ reference cities exist
              but their bias estimates disagree beyond what sampling
              noise would explain. Bias is NOT applied. This is a
              stronger, more specific warning than
              "single_reference_city": it means this source's bias is
              actively known to be context-dependent, not just
              unconfirmed.
            - "uncalibrated_fallback": no reference city data for this
              source at all.
    """

    source: str
    n_reference_buildings: int
    bias: float
    variance: float
    reference_cities: tuple[str, ...]
    confidence: str = "uncalibrated_fallback"

    @property
    def stderr(self) -> float:
        return float(np.sqrt(self.variance))


# A source with fewer than this many overlapping reference-tier buildings
# in a given city is not fit at all for that city: its own bias/variance
# estimate would itself be too noisy to be worth using.
MIN_BUILDINGS_TO_FIT = 20

# Used only when a source could not be calibrated at all (no reference
# city has enough overlapping buildings): a deliberately wide,
# explicitly labelled placeholder, not a confident number. Matches this
# project's own convention elsewhere (e.g. CityProfile.typology_beta_generic
# in risk_viewer) of making an unavoidable uncertainty visible instead of
# hiding it behind a plausible-looking default.
UNCALIBRATED_FALLBACK_STDERR_M = 5.0

# Threshold used both here (bias agreement across reference cities) and
# in fusion.py (per-building source agreement): meta-analysis practice
# generally uses a looser threshold than the common 0.05 specifically
# because these tests have low power with few groups (2 or 3 reference
# cities, or 2 or 3 sources per building, this project's usual case), so
# a stricter 0.05 would miss real heterogeneity more often than it should.
HETEROGENEITY_P_THRESHOLD = 0.10


def fit_error_model(
    comparison: pd.DataFrame, source_column: str, reference_column: str, reference_city: str
) -> SourceErrorModel:
    """Fits bias/variance for one source against the reference column,
    in a single reference city. Not ready to use in fusion.py on its
    own, see pool_across_reference_cities: this is deliberately just
    the per-city measurement, before the cross-city agreement check
    that decides whether its bias may actually be applied.

    Args:
        comparison: a DataFrame with both source_column and
            reference_column populated for at least some rows (others
            are dropped here, not imputed).
        source_column: e.g. "height_ghsl", "height_gba", "height_public_dsm".
        reference_column: the reference tier's column, e.g. "height_reference".
        reference_city: name of the single reference city this fit is
            based on.
    """
    paired = comparison[[source_column, reference_column]].dropna()
    n = len(paired)

    if n < MIN_BUILDINGS_TO_FIT:
        return SourceErrorModel(
            source=source_column,
            n_reference_buildings=n,
            bias=0.0,
            variance=UNCALIBRATED_FALLBACK_STDERR_M**2,
            reference_cities=(reference_city,),
            confidence="uncalibrated_fallback",
        )

    error = paired[source_column] - paired[reference_column]
    bias = float(error.mean())
    # ddof=1: an unbiased sample variance estimate, appropriate since
    # this is itself estimated from a finite sample, not a known
    # population parameter.
    variance = float(error.var(ddof=1))
    return SourceErrorModel(
        source=source_column,
        n_reference_buildings=n,
        bias=bias,
        variance=variance,
        reference_cities=(reference_city,),
        # Provisional: this label is only correct if this ends up being
        # the only reference city for this source. pool_across_reference_cities
        # is what actually decides the final confidence and whether this
        # bias may be used, and always overrides this value.
        confidence="single_reference_city",
    )


def pool_across_reference_cities(city_models: list[SourceErrorModel]) -> SourceErrorModel:
    """Combines one source's per-city SourceErrorModel fits (see
    fit_error_model) into the single model fusion.py actually uses,
    deciding whether the bias may be applied at all.

    Args:
        city_models: one SourceErrorModel per reference city that had
            enough overlapping buildings to fit this source at all
            (already excludes cities below MIN_BUILDINGS_TO_FIT, i.e.
            excludes models with confidence == "uncalibrated_fallback",
            except see the 0-city case below).

    Returns:
        - 0 usable cities: an uncalibrated_fallback model.
        - Exactly 1 usable city: that city's variance is kept, but its
          bias is zeroed out and confidence is "single_reference_city":
          real data, not enough of it to trust the bias's direction
          outside that one city.
        - 2+ usable cities: a heterogeneity test (the same Cochran's Q
          logic fusion.py uses for per-building source agreement,
          applied here to per-city bias agreement instead) decides
          whether the cities' bias estimates are consistent with a
          single common bias. If they agree, an inverse-variance-weighted
          pooled bias is applied ("multi_city_validated"). If they do
          not, the bias is rejected (kept at 0.0), and confidence is
          "bias_rejected_inconsistent", a stronger, more specific signal
          than just having too little data.
    """
    usable = [m for m in city_models if m.confidence != "uncalibrated_fallback"]

    if not usable:
        source = city_models[0].source if city_models else "unknown"
        cities = tuple(dict.fromkeys(c for m in city_models for c in m.reference_cities))
        return SourceErrorModel(
            source=source,
            n_reference_buildings=sum(m.n_reference_buildings for m in city_models),
            bias=0.0,
            variance=UNCALIBRATED_FALLBACK_STDERR_M**2,
            reference_cities=cities,
            confidence="uncalibrated_fallback",
        )

    source = usable[0].source
    all_cities = tuple(dict.fromkeys(c for m in usable for c in m.reference_cities))
    total_n = sum(m.n_reference_buildings for m in usable)

    if len(usable) == 1:
        return SourceErrorModel(
            source=source,
            n_reference_buildings=total_n,
            bias=0.0,
            variance=usable[0].variance,
            reference_cities=all_cities,
            confidence="single_reference_city",
        )

    # Standard error of each city's own bias estimate (standard error
    # of the mean), distinct from the per-building error variance
    # itself: this is what a bias measured from n_i buildings is
    # uncertain by, as an estimate of a possibly-transferable bias.
    bias_values = np.array([m.bias for m in usable])
    bias_stderr = np.array([math.sqrt(m.variance / m.n_reference_buildings) for m in usable])
    weights = 1.0 / bias_stderr**2

    pooled_bias = float(np.sum(bias_values * weights) / np.sum(weights))

    q = float(np.sum(weights * (bias_values - pooled_bias) ** 2))
    df = len(usable) - 1
    p_value = float(1.0 - stats.chi2.cdf(q, df=df))

    # Pooled residual (per-building) variance, used for fusion weighting
    # regardless of whether the bias itself is trusted: a simple sample-
    # size-weighted average across cities.
    total_weighted_variance = sum(m.variance * m.n_reference_buildings for m in usable)
    pooled_variance = total_weighted_variance / total_n

    if p_value >= HETEROGENEITY_P_THRESHOLD:
        return SourceErrorModel(
            source=source,
            n_reference_buildings=total_n,
            bias=pooled_bias,
            variance=pooled_variance,
            reference_cities=all_cities,
            confidence="multi_city_validated",
        )

    return SourceErrorModel(
        source=source,
        n_reference_buildings=total_n,
        bias=0.0,
        variance=pooled_variance,
        reference_cities=all_cities,
        confidence="bias_rejected_inconsistent",
    )
