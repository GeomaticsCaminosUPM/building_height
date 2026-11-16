"""Turn labelled roof-part pixels into regularized polygons with per-part statistics.

For each label produced by :func:`building_height.roof_parts._segment.segment_roof`,
vectorizes its pixel mask (``rasterio.features.shapes``), regularizes the
resulting polygon to prefer straight, right-angled edges
(:func:`building_height._regularize.regularize`), and summarizes the part's
elevation and gradient: the median elevation, the mean gradient magnitude, and
the magnitude-weighted circular mean gradient bearing (the part's downslope
aspect).
"""

from __future__ import annotations

import numpy as np
import rasterio as rio
import rasterio.features
from shapely.geometry import shape as shapely_shape

from .._regularize import regularize


def _weighted_mean_bearing(bearing_deg: np.ndarray, weights: np.ndarray) -> float:
    """Weighted circular mean of bearings.

    Args:
        bearing_deg (np.ndarray): Bearings in degrees.
        weights (np.ndarray): Per-bearing weights; uniform if they sum to ~0.

    Returns:
        float: Mean bearing in ``[0, 360)``, or ``NaN`` if empty.
    """
    if len(bearing_deg) == 0:
        return float("nan")
    if weights.sum() <= 1e-9:
        weights = np.ones_like(weights)
    radians = np.radians(bearing_deg)
    mean_sin = np.sum(weights * np.sin(radians))
    mean_cos = np.sum(weights * np.cos(radians))
    return float(np.degrees(np.arctan2(mean_sin, mean_cos)) % 360)


def vectorize_parts(
    building_id,
    labels: np.ndarray,
    elevation: np.ndarray,
    magnitude: np.ndarray,
    bearing_deg: np.ndarray,
    invalid: np.ndarray,
    footprint_bounds: tuple[float, float, float, float],
    simplify_tolerance: float,
) -> list[dict]:
    """Vectorize every label in a segmented roof window into a part record.

    Args:
        building_id (Any): Identifier copied into every emitted record.
        labels (np.ndarray): Integer part labels from :func:`segment_roof`.
        elevation (np.ndarray): DSM elevation array, same shape as ``labels``.
        magnitude (np.ndarray): Gradient magnitude array, same shape as ``labels``.
        bearing_deg (np.ndarray): Gradient bearing array (degrees), same shape as ``labels``.
        invalid (np.ndarray): Boolean nodata mask, same shape as ``labels``.
        footprint_bounds (tuple[float, float, float, float]): ``(minx, miny,
            maxx, maxy)`` of the sampled window, used to georeference pixels.
        simplify_tolerance (float): Passed to :func:`building_height._regularize.regularize`.

    Returns:
        list[dict]: One ``{"building_id", "geometry", "height", "gradient",
            "direction"}`` dict per surviving part.
    """
    transform = rio.transform.from_bounds(*footprint_bounds, labels.shape[1], labels.shape[0])
    mask = labels > 0
    records = []

    for geom_json, value in rio.features.shapes(labels.astype(np.int32), mask=mask, transform=transform):
        part_mask = (labels == int(value)) & ~invalid
        part_elev = elevation[part_mask]
        if len(part_elev) == 0:
            continue
        part_mag = magnitude[part_mask]
        part_bearing = bearing_deg[part_mask]

        geom = regularize(shapely_shape(geom_json), simplify_tolerance)

        records.append({
            "building_id": building_id,
            "geometry": geom,
            "height": float(np.median(part_elev)),
            "gradient": float(np.mean(part_mag)),
            "direction": _weighted_mean_bearing(part_bearing, part_mag),
        })

    return records
