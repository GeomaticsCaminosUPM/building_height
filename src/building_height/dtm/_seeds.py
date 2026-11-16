"""Robust ground-elevation picking from a DSM pixel neighbourhood.

Shared by both DTM methods: a candidate ground location is never trusted from
a single pixel. Instead a small DSM neighbourhood around it is read, and the
elevation of its **lowest statistically significant histogram mode** is used.
This matters because both a street sample point and an automatically detected
"ground" pixel neighbourhood can be partly occluded (parked cars, trees,
bridges, roof overhangs): a plain mean or minimum would be biased by the
occluding objects, while the low-elevation histogram mode isolates the bare
ground plateau specifically. If the neighbourhood has no distinguishable mode
but is small enough in elevation range to plausibly be a single homogeneous
surface, its median is used instead of discarding it outright.
"""

from __future__ import annotations

import numpy as np
import scipy.signal


def lowest_significant_mode(
    pixels: np.ndarray,
    nodata: float,
    min_valid_count: float,
    max_flat_range: float,
    bins: int = 5,
) -> float | None:
    """Elevation of the lowest statistically significant histogram mode in a pixel window.

    Args:
        pixels (np.ndarray): Elevation samples (any shape, flattened internally).
        nodata (float): Nodata sentinel to discard.
        min_valid_count (float): Minimum number of valid pixels required to attempt an estimate.
        max_flat_range (float): Maximum elevation range (metres) accepted as a single
            homogeneous surface when no histogram mode stands out.
        bins (int): Number of histogram bins.

    Returns:
        float | None: The estimated ground elevation, or ``None`` if unreliable.
    """
    values = np.asarray(pixels).flatten()
    values = values[~np.isnan(values)]
    values = values[values != nodata]
    if len(values) < min_valid_count:
        return None

    hist, bin_edges = np.histogram(values, bins=bins)
    hist = hist / hist.sum()
    threshold = np.mean(hist) + np.std(hist)
    hist = np.array([0, *hist])

    peak_ids, _ = scipy.signal.find_peaks(hist, height=threshold)
    if len(peak_ids) == 0:
        if (bin_edges[-1] - bin_edges[0]) < max_flat_range:
            return float(np.median(values))
        return None

    p = int(np.min(peak_ids)) - 1
    window = values[(values > bin_edges[p]) & (values < bin_edges[p + 1])]
    return float(np.median(window)) if len(window) else None
