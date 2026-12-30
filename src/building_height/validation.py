"""Agreement of building heights with noisy references (floor surveys, GBA).

Robust, scale-free metrics, since surveys contain miscounted floors and
mismatched footprints: Spearman correlation, implied floor height (median
``height / floors``), share of buildings within +-1 floor after dividing by
that floor height, and median absolute difference to a reference height.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

__all__ = ["compare_heights", "height_errors"]


def compare_heights(
    heights: pd.DataFrame,
    reference_floors: pd.Series | None = None,
    reference_heights: pd.Series | None = None,
    implausible_below: float = 1.5,
) -> pd.DataFrame:
    """Agreement of each height column with a floor survey and/or a reference height.

    Args:
        heights (pd.DataFrame): One column per height estimate (metres), rows = buildings.
        reference_floors (pd.Series | None): Surveyed number of floors, aligned with ``heights``.
        reference_heights (pd.Series | None): Another height estimate (metres, e.g. GBA),
            aligned with ``heights``.
        implausible_below (float): Heights below this (metres) are counted in ``below_min``.

    Returns:
        pd.DataFrame: A ``DataFrame`` indexed by the columns of ``heights`` with
            ``n_buildings``, ``median_height_m``, ``below_min``, and -- when the
            corresponding reference is given -- ``survey_n``,
            ``survey_spearman``, ``implied_floor_height_m``,
            ``survey_within_1_floor``, ``survey_median_abs_floor_error``,
            ``reference_n``, ``reference_spearman``, ``reference_median_abs_diff_m``.
    """
    rows = []
    for column in heights.columns:
        h = pd.to_numeric(heights[column], errors="coerce").astype(float)
        row = {"height": column, "n_buildings": int(h.notna().sum()), "median_height_m": float(h.median()),
               "below_min": int((h < implausible_below).sum())}
        if reference_floors is not None:
            floors = pd.to_numeric(reference_floors, errors="coerce").astype(float)
            m = h.notna() & floors.notna() & (floors > 0)
            if m.sum() > 1:
                floor_height = float(np.median(h[m] / floors[m]))
                error = (h[m] / floor_height - floors[m]).abs()
                row.update(
                    survey_n=int(m.sum()),
                    survey_spearman=float(h[m].corr(floors[m], method="spearman")),
                    implied_floor_height_m=floor_height,
                    survey_within_1_floor=float(np.mean(error <= 1)),
                    survey_median_abs_floor_error=float(error.median()),
                )
        if reference_heights is not None:
            reference = pd.to_numeric(reference_heights, errors="coerce").astype(float)
            m = h.notna() & reference.notna()
            if m.sum() > 1:
                row.update(
                    reference_n=int(m.sum()),
                    reference_spearman=float(h[m].corr(reference[m], method="spearman")),
                    reference_median_abs_diff_m=float(np.median((h[m] - reference[m]).abs())),
                )
        rows.append(row)
    return pd.DataFrame(rows).set_index("height")


def height_errors(heights: pd.DataFrame, reference: pd.Series, tolerance: float = 3.0) -> pd.DataFrame:
    """Error of each height column against a reference height, in metres.

    Args:
        heights (pd.DataFrame): One column per height estimate, rows = buildings.
        reference (pd.Series): Reference height, aligned with ``heights``.
        tolerance (float): Error (metres) counted in ``within``.

    Returns:
        pd.DataFrame: Indexed by the columns of ``heights``, with ``n``, ``bias`` (mean of
            estimate minus reference), ``mae``, ``rmse``, ``within`` (share of the buildings)
            and ``spearman``.
    """
    rows = {}
    for column in heights.columns:
        error = (heights[column] - reference).dropna()
        rows[column] = {
            "n": len(error), "bias": error.mean(), "mae": error.abs().mean(), "rmse": float(np.sqrt((error**2).mean())),
            "within": (error.abs() <= tolerance).mean(),
            "spearman": heights[column].corr(reference, method="spearman"),
        }
    return pd.DataFrame.from_dict(rows, orient="index")
