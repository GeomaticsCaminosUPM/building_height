"""Automatic per-source quality gate.

A source that runs without raising an exception is not necessarily
usable. The real case that motivated this: Copernicus GLO-30 through
building_height's from_statistics method returned a value for only 34
of 2,215 buildings in one hillside-terrain target neighborhood, and
even after the plausibility bound fix, a source that only covers 1.5%
of a city is more likely to mislead the fusion step (it still gets
weighted by its Santo Domingo-calibrated variance, which says nothing
about how rare its coverage is here) than to help it.

This module checks, after each source has been sampled, whether its
yield is high enough to be worth including at all for this run. If not,
the whole column is nulled out and a clear warning is logged explaining
why, rather than quietly feeding a near-empty, uninformative source into
calibration or fusion.
"""

from __future__ import annotations

import pandas as pd

from building_height.remote._logging import get_logger

logger = get_logger(__name__)

# Below this fraction of footprints getting a real (non-NaN) value, a
# source is treated as unusable for this run, not just sparse. Chosen
# to be well below GHS-BUILT-H and GBA's typical real-world yield
# (essentially 100% and about 96% respectively, see README.md), and
# well above what a source that is fundamentally struggling with this
# AOI's terrain/resolution produces (Copernicus gave 1.5% in Lomas del
# Centinela's hillside terrain before this gate existed).
MIN_YIELD_FRACTION = 0.10


def assess_source_yield(
    values: pd.Series, source_name: str, min_yield_fraction: float = MIN_YIELD_FRACTION
) -> pd.Series:
    """Checks a source's real (non-NaN) yield across a city's footprints.

    Args:
        values: the source's raw per-building values, indexed like the
            footprints, NaN where no value was obtained or it failed a
            plausibility check upstream.
        source_name: for the log message, e.g. "height_public_dsm".
        min_yield_fraction: below this fraction, the whole source is
            disabled for this run (see this module's docstring).

    Returns:
        values unchanged if the yield is acceptable, otherwise an
        all-NaN Series of the same shape, with a warning logged
        explaining exactly why (the actual fraction and the threshold,
        not just "something went wrong").
    """
    n_total = len(values)
    n_valid = int(values.notna().sum())
    yield_fraction = n_valid / n_total if n_total else 0.0

    if yield_fraction < min_yield_fraction:
        logger.warning(
            "%s: only %d of %d buildings (%.1f%%) got a value, below the %.0f%% minimum "
            "yield threshold. Disabling this source for this run rather than including a "
            "near-empty, likely-unrepresentative column in calibration/fusion.",
            source_name,
            n_valid,
            n_total,
            yield_fraction * 100,
            min_yield_fraction * 100,
        )
        return pd.Series(float("nan"), index=values.index, name=values.name)

    logger.info(
        "%s: %d of %d buildings (%.1f%%) got a value, above the %.0f%% minimum yield threshold.",
        source_name,
        n_valid,
        n_total,
        yield_fraction * 100,
        min_yield_fraction * 100,
    )
    return values
