"""Gradient-continuity pixel segmentation for a single footprint's roof.

Classifies pixels as **continuous** (part of a smooth, possibly sloped, roof
plane) whenever their gradient magnitude is not a statistical outlier for
that specific roof, then labels connected components of continuous pixels as
candidate parts, and finally grows/merges those labels so every pixel in the
footprint belongs to some part and no part is smaller than a minimum size.
See :mod:`building_height.roof_parts` for the full rationale.
"""

from __future__ import annotations

import numpy as np
import scipy.ndimage

from ._gradient_field import gradient_field


def _grow_labels(labels: np.ndarray, invalid: np.ndarray) -> np.ndarray:
    """Assign every zero/invalid pixel the label of its nearest labelled pixel."""
    idx = scipy.ndimage.distance_transform_edt(labels == 0, return_distances=False, return_indices=True)
    grown = labels[tuple(idx)]
    grown[invalid] = 0
    return grown


def _discontinuity_threshold(magnitude: np.ndarray, invalid: np.ndarray, k: float, floor: float) -> float:
    sample = magnitude[~invalid]
    median = np.median(sample)
    mad = np.median(np.abs(sample - median)) * 1.4826
    return max(median + k * mad, floor)


def _merge_small_parts(labels: np.ndarray, invalid: np.ndarray, min_pixels: int) -> np.ndarray:
    sizes = scipy.ndimage.sum(np.ones_like(labels), labels, index=np.arange(1, labels.max() + 1))
    small = set(np.where(sizes < min_pixels)[0] + 1)
    if not small:
        return labels
    stripped = labels.copy()
    stripped[np.isin(labels, list(small))] = 0
    if not (stripped > 0).any():
        return labels
    return _grow_labels(stripped, invalid)


def segment_roof(
    elevation: np.ndarray,
    invalid: np.ndarray,
    resolution: tuple[float, float],
    gradient_threshold_k: float,
    min_gradient_threshold: float,
    min_area_fraction: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Segment one footprint's pixel window into gradient-continuous roof parts.

    Args:
        elevation: 2-D DSM elevation array for the footprint window.
        invalid: Boolean mask, ``True`` where ``elevation`` is nodata/NaN.
        resolution: ``(x, y)`` pixel size in metres.
        gradient_threshold_k: Robust (MAD-based) standard deviations above the
            roof's median gradient magnitude a pixel must exceed to be a boundary.
        min_gradient_threshold: Absolute floor for the discontinuity threshold.
        min_area_fraction: Minimum part size, as a fraction of valid pixels,
            below which a part is merged into its nearest larger neighbour.

    Returns:
        ``(labels, magnitude, bearing_deg)``: integer part labels (0 = invalid
        pixel), and the gradient magnitude/bearing fields used to derive them.
    """
    if invalid.all():
        z = np.zeros_like(elevation)
        return z.astype(int), z, z

    magnitude, bearing_deg, magnitude_smoothed = gradient_field(elevation, invalid, resolution)

    threshold = _discontinuity_threshold(magnitude_smoothed, invalid, gradient_threshold_k, min_gradient_threshold)
    continuous = (magnitude_smoothed < threshold) & (~invalid)

    labels, n_labels = scipy.ndimage.label(continuous, structure=np.ones((3, 3)))
    if n_labels == 0:
        labels = (~invalid).astype(int)

    labels = _grow_labels(labels, invalid)

    min_pixels = max(4, int(min_area_fraction * (~invalid).sum()))
    labels = _merge_small_parts(labels, invalid, min_pixels)

    return labels, magnitude, bearing_deg
