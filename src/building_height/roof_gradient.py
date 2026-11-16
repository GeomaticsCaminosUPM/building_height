"""Roof inclination (gradient) analysis and pitch-pattern classification.

This module answers three related but distinct questions:

1. **"How steep is this roof, overall?"** -- :func:`median_gradient`, a
   simple, dependency-light statistic: the median DSM gradient magnitude
   sampled inside each (edge-eroded) footprint. It is deliberately simple and
   does *not* attempt to separate structural steps from genuine slope -- use
   it as a quick, whole-building steepness indicator, not for anything
   direction-aware.

2. **"What is each roof part's inclination, direction and extent?"** --
   :func:`part_statistics`, which adds each part's planar ``area`` to the
   table already produced by :func:`building_height.roof_parts.roof_parts`
   (which already carries ``height``, ``gradient`` and ``direction`` -- the
   part's downslope compass bearing, degrees clockwise from north -- per
   part), ready to plot or join back onto the footprints.

3. **"What pitch *pattern* does the whole roof follow?"** --
   :func:`classify_roof_direction`. A minority of sloped-roof parts having
   very different, scattered directions is common even on an otherwise simple
   gable roof (dormers, small setbacks, noise) and must not be over-read as
   "the roof has many directions" -- conversely, a structural step between two
   flat parts is not a "roof direction" at all. The classifier therefore:

   - Discards parts whose gradient is below ``flat_gradient_threshold``
     (flat: they carry no directional information) and, of the sloped
     remainder, only trusts parts that pass ``min_direction_gradient``
     (genuinely pitched, not just a slightly noisy near-flat surface).
   - Builds a footprint-area-weighted circular histogram of the surviving
     parts' downslope bearings (36 bins of 10 degrees, circularly wrapped)
     and finds its peaks (``scipy.signal.find_peaks`` on the histogram
     tiled three times to allow wrap-around detection).
   - Keeps only peaks whose supporting area is at least
     ``min_peak_area_fraction`` of the total sloped area -- this is what
     prevents a handful of noisy/small parts from registering as a spurious
     extra "direction".
   - Classifies the building from the surviving peak count and spacing:
     ``"flat"`` (no sloped area), ``"single_pitch"`` (one direction),
     ``"gable"`` (exactly two peaks roughly ``180`` degrees apart, within
     ``opposite_tolerance_deg``), ``"hip"`` (four or more peaks reasonably
     spread across the compass, i.e. covering all sides with no gap larger
     than ``max_gap_deg``), or ``"complex"`` for anything else (e.g. two
     peaks not opposite each other, or three peaks).
"""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import pandas as pd
import scipy.signal

from . import defaults
from ._raster import resolve_nodata, sample_raster


def median_gradient(
    dsm_path: str,
    footprints: gpd.GeoSeries,
    resolution: tuple[float, float] = defaults.DTM.RESOLUTION,
    edge_buffer: float = defaults.RoofGradient.EDGE_BUFFER,
    nodata: float | None = defaults.DTM.NODATA,
) -> list[float | None]:
    """Median DSM gradient magnitude inside each footprint: a simple overall steepness index.

    Args:
        dsm_path (str): Path to the DSM raster.
        footprints (gpd.GeoSeries): Building footprint polygons.
        resolution (tuple[float, float]): ``(x, y)`` sampling resolution in metres.
        edge_buffer (float): Inward buffer (metres) applied before sampling, to
            avoid wall/edge pixels.
        nodata (float | None): Nodata sentinel in the DSM, or ``None`` to
            auto-resolve (see :func:`building_height._raster.resolve_nodata`).

    Returns:
        list[float | None]: Median gradient magnitude (elevation units per
            metre) per footprint, ``None`` if no valid pixels were sampled.
    """
    nodata = resolve_nodata(dsm_path, nodata)
    gdf = gpd.GeoDataFrame({"_id": range(len(footprints))}, geometry=footprints.geometry, crs=footprints.crs)
    gdf = gdf.to_crs(gdf.estimate_utm_crs())
    eroded = gdf.geometry.buffer(-edge_buffer)
    sample_geom = gpd.GeoSeries(np.where(eroded.is_empty, gdf.geometry, eroded), crs=gdf.crs)

    def reduce(pixels):
        """Median gradient magnitude of one window, or ``None``.

        Args:
            pixels (np.ndarray | None): ``(bands, rows, cols)`` window, ``None`` if empty.

        Returns:
            float | None: Median gradient magnitude.
        """
        if pixels is None:
            return None
        elevation = pixels[0, :, :].astype(np.float64)
        invalid = (elevation == nodata) | np.isnan(elevation)
        if invalid.all():
            return None
        masked = np.ma.masked_where(invalid, elevation)
        gy = np.gradient(masked, resolution[1], axis=0)
        gx = np.gradient(masked, resolution[0], axis=1)
        magnitude = np.sqrt(gx**2 + gy**2).compressed()
        return float(np.median(magnitude)) if len(magnitude) else None

    return list(sample_raster(dsm_path, sample_geom, resolution=resolution, crop=True, nodata=nodata, function=reduce))


def part_statistics(parts: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Add each roof part's planar area to the table produced by :func:`building_height.roof_parts.roof_parts`.

    Args:
        parts (gpd.GeoDataFrame): Output of
            :func:`building_height.roof_parts.roof_parts`, in a projected CRS.

    Returns:
        gpd.GeoDataFrame: Copy of ``parts`` with an added ``area`` column
            (planar units of ``parts.crs``).
    """
    result = parts.copy()
    result["area"] = result.geometry.area
    return result


def _weighted_circular_peaks(bearings_deg: np.ndarray, weights: np.ndarray, n_bins: int) -> list[tuple[float, float]]:
    """Find the peaks of a weighted circular bearing histogram.

    Args:
        bearings_deg (np.ndarray): Bearings in degrees.
        weights (np.ndarray): Weight of each bearing (e.g. part area).
        n_bins (int): Number of histogram bins over 360 degrees.

    Returns:
        list[tuple[float, float]]: ``(peak_bearing_deg, peak_weight_fraction)`` per peak.
    """
    bin_edges = np.linspace(0, 360, n_bins + 1)
    hist, _ = np.histogram(bearings_deg, bins=bin_edges, weights=weights)
    total = hist.sum()
    if total <= 0:
        return []
    fractions = hist / total

    tiled = np.tile(fractions, 3)
    peak_idx, _ = scipy.signal.find_peaks(tiled, distance=max(1, n_bins // 8))
    peak_idx = [i - n_bins for i in peak_idx if n_bins <= i < 2 * n_bins]

    bin_centers = (bin_edges[:-1] + bin_edges[1:]) / 2
    return [(float(bin_centers[i]), float(fractions[i])) for i in peak_idx]


def classify_roof_direction(
    parts: gpd.GeoDataFrame,
    building_id_column: str = "building_id",
    flat_gradient_threshold: float = defaults.RoofGradient.FLAT_GRADIENT_THRESHOLD,
    min_direction_gradient: float = defaults.RoofGradient.MIN_DIRECTION_GRADIENT,
    min_peak_area_fraction: float = defaults.RoofGradient.MIN_PEAK_AREA_FRACTION,
    opposite_tolerance_deg: float = defaults.RoofGradient.OPPOSITE_TOLERANCE_DEG,
    max_gap_deg: float = defaults.RoofGradient.MAX_GAP_DEG,
    n_bins: int = defaults.RoofGradient.HISTOGRAM_BINS,
) -> pd.DataFrame:
    """Classify each building's roof pitch pattern from its segmented parts.

    Args:
        parts (gpd.GeoDataFrame): Output of :func:`building_height.roof_parts.roof_parts`
            in a projected CRS; ``direction`` is a compass bearing.
        building_id_column (str): Column identifying each part's building.
        flat_gradient_threshold (float): Gradient below which a part is flat
            and excluded from directional analysis.
        min_direction_gradient (float): Minimum gradient for a part to carry
            directional information.
        min_peak_area_fraction (float): Minimum fraction of a building's sloped
            area a histogram peak must hold to count as a roof direction.
        opposite_tolerance_deg (float): Maximum deviation from 180 degrees for
            two peaks to be ``"gable"``.
        max_gap_deg (float): Maximum angular gap between consecutive peaks for
            a 4+-peak roof to be ``"hip"``.
        n_bins (int): Number of bins in the circular bearing histogram.

    Returns:
        pd.DataFrame: Indexed by building id, with ``roof_type`` (``"flat"``,
            ``"single_pitch"``, ``"gable"``, ``"hip"`` or ``"complex"``) and
            ``directions_deg`` (peak bearings in degrees).
    """
    parts = part_statistics(parts)
    results = []

    for building_id, group in parts.groupby(building_id_column):
        total_area = group["area"].sum()
        sloped = group[group["gradient"] >= flat_gradient_threshold]
        sloped = sloped[sloped["gradient"] >= min_direction_gradient]
        sloped_area = sloped["area"].sum()

        if total_area <= 0 or sloped_area / total_area < min_peak_area_fraction:
            results.append({building_id_column: building_id, "roof_type": "flat", "directions_deg": []})
            continue

        peaks = _weighted_circular_peaks(sloped["direction"].to_numpy(), sloped["area"].to_numpy(), n_bins)
        peaks = [(angle, frac) for angle, frac in peaks if frac * sloped_area / total_area >= min_peak_area_fraction]
        angles = sorted(a for a, _ in peaks)

        if len(angles) == 0:
            roof_type = "flat"
        elif len(angles) == 1:
            roof_type = "single_pitch"
        elif len(angles) == 2:
            diff = abs(angles[1] - angles[0])
            diff = min(diff, 360 - diff)
            roof_type = "gable" if abs(diff - 180) <= opposite_tolerance_deg else "complex"
        elif len(angles) >= 4:
            gaps = [(angles[(i + 1) % len(angles)] - angles[i]) % 360 for i in range(len(angles))]
            roof_type = "hip" if max(gaps) <= max_gap_deg else "complex"
        else:
            roof_type = "complex"

        results.append({building_id_column: building_id, "roof_type": roof_type, "directions_deg": angles})

    return pd.DataFrame(results).set_index(building_id_column)
