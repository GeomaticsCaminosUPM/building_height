"""Building height estimation from a DSM/DTM pair and footprint polygons.

Building height is computed, per footprint, as::

    height = roof_elevation - ground_elevation

where ``roof_elevation`` is a robust statistic of the DSM sampled inside the
footprint and ``ground_elevation`` is the DTM sampled around the footprint.
Both statistics have to be robust against real, systematic contamination
sources rather than simple max/min:

Why not just take the DSM maximum inside the footprint?
---------------------------------------------------------
- **Multi-part roofs**: a single footprint polygon commonly covers a building
  with several roof planes at different elevations (a stepped massing, a
  lower annex, a courtyard). The *true* roof height a designer or hazard
  model cares about is the elevation of the dominant, structurally
  significant roof plane, not necessarily its single highest pixel.
- **Antennas, chimneys, rooftop equipment**: these produce a handful of very
  high DSM pixels that are not "the building height".
- **Footprint/DSM misregistration at the edges**: pixels straddling the
  footprint boundary are frequently a blend of wall/roof and ground/adjacent
  surface reflectance (mixed pixels), or fall on the building's own shadow,
  and bias any simple statistic. Some footprints also include ground-level
  courtyards or setback plazas that are genuinely low, not "part of the roof".

The approach implemented here (:func:`roof_elevation`) is:

1. **Erode the footprint** inward by ``edge_buffer`` metres before sampling,
   discarding boundary-mixed pixels entirely.
2. Build a histogram of the surviving DSM pixels and find its local modes
   (``scipy.signal.find_peaks``) -- each mode is interpreted as a distinct
   "plateau" of the roof (a structural part or an artifact cluster).
3. Reject modes/peaks that do not span at least ``min_pixel_fraction`` of the
   sampled pixels: an antenna, a chimney or a handful of noisy edge pixels
   will not accumulate enough pixels to form such a mode, while a genuine
   secondary roof part will.
4. Take the **highest surviving mode** as the roof elevation (median of the
   pixels within that histogram bin, for robustness to noise inside the mode
   itself).

Ground elevation (:func:`ground_elevation`) is sampled from the DTM in a ring
around the footprint (footprint buffered outward by ``buffer``, minus the
footprint itself) rather than from directly beneath the building, because the
DTM has no real data there anyway -- it was interpolated across the very same
excluded area by :mod:`building_height.dtm`. Sampling the ring instead avoids
compounding interpolation uncertainty with sampling uncertainty and better
represents the elevation the building actually sits on when the terrain is
sloped (the median of the ring approximates the elevation at the footprint's
perimeter).

:func:`building_height` combines both into a single ``building_height`` column
alongside the two elevations, aligned to the input footprints' index.

Negative heights
-----------------
A building cannot physically have a negative height, so ``roof_elevation <
ground_elevation`` always means *something upstream is unreliable for that
specific building*, not that the building is somehow below ground. The two
most common causes are a bad roof read (e.g. a very small or oddly-shaped
footprint where too few pixels survive erosion for
:func:`roof_elevation`'s histogram-mode logic to be trustworthy) and DTM
interpolation ambiguity: the DTM's ground samples are inevitably sparser than
the DSM, and linear/TIN interpolation between two genuinely valid but
widely-spaced ground points that straddle a real, sharp terrain feature (a
riverbank, a bluff, an escarpment) can assign an implausible "ground level" to
a building sited in between, purely from how far apart its nearest ground
samples happen to be, not from any error in those samples themselves. Rather
than silently propagate a physically impossible negative number into
downstream analysis (roof parts, slenderness, ...), :func:`building_height`
nulls out (sets to ``NaN``) any result below ``min_height`` and warns with a
count, so unreliable buildings are visible rather than silently wrong.
"""

from __future__ import annotations

import warnings

import geopandas as gpd
import numpy as np
import pandas as pd
import scipy.signal

from . import defaults
from ._raster import resolve_nodata, sample_raster


def _mode_elevation(pixels: np.ndarray, nodata: float, min_pixel_fraction: float, bins: int, highest: bool) -> float | None:
    """Robust elevation from the highest (or lowest) sufficiently-populated histogram mode."""
    valid = pixels[(pixels != nodata) & ~np.isnan(pixels)]
    if len(valid) == 0:
        return None

    hist, bin_edges = np.histogram(valid, bins=bins)
    fractions = hist / hist.sum()

    candidate_bins = np.where(fractions >= min_pixel_fraction)[0]
    if len(candidate_bins) == 0:
        # No mode is populated enough: fall back to the overall median, which
        # is only reliable if the pixel population is reasonably homogeneous.
        spread = bin_edges[-1] - bin_edges[0]
        if spread < 10 * np.median(np.abs(np.diff(bin_edges))):
            return float(np.median(valid))
        return None

    b = candidate_bins.max() if highest else candidate_bins.min()
    window = valid[(valid >= bin_edges[b]) & (valid <= bin_edges[b + 1])]
    return float(np.median(window)) if len(window) else None


def roof_elevation(
    dsm_path: str,
    footprints: gpd.GeoSeries,
    resolution: tuple[float, float] = defaults.DTM.RESOLUTION,
    edge_buffer: float = defaults.Height.EDGE_BUFFER,
    min_pixel_fraction: float = defaults.Height.MIN_PIXEL_FRACTION,
    bins: int = defaults.Height.HISTOGRAM_BINS,
    nodata: float = defaults.DTM.NODATA,
) -> list[float | None]:
    """Estimate a robust roof elevation per footprint from the DSM.

    Args:
        dsm_path: Path to the DSM raster.
        footprints: Building footprint polygons.
        resolution: ``(x, y)`` sampling resolution in metres.
        edge_buffer: Inward buffer (metres) applied to each footprint before
            sampling, to discard boundary-mixed pixels.
        min_pixel_fraction: Minimum fraction of sampled pixels a histogram
            mode must contain to be considered a real roof plane rather than
            noise/antennas/edge artifacts.
        bins: Number of histogram bins used to detect modes.
        nodata: Nodata sentinel in the DSM.

    Returns:
        A list aligned with ``footprints.index``, each entry the estimated
        roof elevation, or ``None`` if it could not be determined.
    """
    nodata = resolve_nodata(dsm_path, nodata)
    gdf = gpd.GeoDataFrame({"_id": range(len(footprints))}, geometry=footprints.geometry, crs=footprints.crs)
    gdf = gdf.to_crs(gdf.estimate_utm_crs())
    eroded = gdf.geometry.buffer(-edge_buffer)
    sample_geom = gpd.GeoSeries(np.where(eroded.is_empty, gdf.geometry, eroded), crs=gdf.crs)

    def reduce(pixels):
        if pixels is None:
            return None
        return _mode_elevation(pixels[0, :, :], nodata, min_pixel_fraction, bins, highest=True)

    values = sample_raster(dsm_path, sample_geom, resolution=resolution, crop=True, nodata=nodata, function=reduce)
    return list(values)


def ground_elevation(
    dtm_path: str,
    footprints: gpd.GeoSeries,
    resolution: tuple[float, float] = defaults.DTM.RESOLUTION,
    buffer: float = defaults.Height.GROUND_BUFFER,
    nodata: float = defaults.DTM.NODATA,
) -> list[float | None]:
    """Estimate the ground elevation a building sits on, from a ring around its footprint.

    Args:
        dtm_path: Path to the DTM raster (e.g. produced by :mod:`building_height.dtm`).
        footprints: Building footprint polygons.
        resolution: ``(x, y)`` sampling resolution in metres.
        buffer: Outward ring width (metres) sampled around each footprint.
        nodata: Nodata sentinel in the DTM.

    Returns:
        A list aligned with ``footprints.index``, each entry the median DTM
        elevation of the ring around that footprint, or ``None`` if unavailable.
    """
    nodata = resolve_nodata(dtm_path, nodata)
    gdf = gpd.GeoDataFrame({"_id": range(len(footprints))}, geometry=footprints.geometry, crs=footprints.crs)
    gdf = gdf.to_crs(gdf.estimate_utm_crs())
    ring = gdf.geometry.buffer(buffer).difference(gdf.geometry)

    def reduce(pixels):
        if pixels is None:
            return None
        valid = pixels[0, :, :]
        valid = valid[(valid != nodata) & ~np.isnan(valid)]
        return float(np.median(valid)) if len(valid) else None

    values = sample_raster(dtm_path, gpd.GeoSeries(ring, crs=gdf.crs), resolution=resolution, crop=True, nodata=nodata, function=reduce)
    return list(values)


def building_height(
    dsm_path: str,
    dtm_path: str,
    footprints: gpd.GeoDataFrame,
    resolution: tuple[float, float] = defaults.DTM.RESOLUTION,
    edge_buffer: float = defaults.Height.EDGE_BUFFER,
    ground_buffer: float = defaults.Height.GROUND_BUFFER,
    min_pixel_fraction: float = defaults.Height.MIN_PIXEL_FRACTION,
    nodata: float = defaults.DTM.NODATA,
    min_height: float | None = defaults.Height.MIN_HEIGHT,
) -> gpd.GeoDataFrame:
    """Compute building height and its supporting elevations for a set of footprints.

    Args:
        dsm_path: Path to the DSM raster.
        dtm_path: Path to the DTM raster, e.g. from :func:`building_height.dtm.from_streets`
            or :func:`building_height.dtm.from_statistics`.
        footprints: Building footprint polygons.
        resolution: ``(x, y)`` sampling resolution in metres.
        edge_buffer: Inward buffer (metres) applied before sampling the roof,
            see :func:`roof_elevation`.
        ground_buffer: Outward ring width (metres) sampled for ground
            elevation, see :func:`ground_elevation`.
        min_pixel_fraction: Minimum histogram-mode pixel fraction, see
            :func:`roof_elevation`.
        nodata: Nodata sentinel shared by the DSM and DTM.
        min_height: Minimum physically plausible height; any lower result
            (including negative) is set to ``NaN`` instead of returned as-is,
            since it signals an unreliable roof/ground read rather than a
            real measurement (see the module docstring's "Negative heights"
            section). Set to ``None`` to disable and return raw values.

    Returns:
        A copy of ``footprints`` with three added columns: ``roof_elevation``,
        ``ground_elevation`` and ``building_height`` (their difference,
        ``NaN`` where implausibly low -- see ``min_height``).
    """
    result = footprints.copy()
    result["roof_elevation"] = roof_elevation(dsm_path, footprints.geometry, resolution, edge_buffer, min_pixel_fraction, nodata=nodata)
    result["ground_elevation"] = ground_elevation(dtm_path, footprints.geometry, resolution, ground_buffer, nodata=nodata)
    result["building_height"] = result["roof_elevation"] - result["ground_elevation"]

    if min_height is not None:
        implausible = result["building_height"] < min_height
        n_implausible = int(implausible.sum())
        if n_implausible > 0:
            warnings.warn(
                f"{n_implausible} of {len(result)} buildings had an implausible height "
                f"(< {min_height} m, including any negative) and were set to NaN. This "
                "usually means an unreliable roof read or DTM interpolation ambiguity "
                "for those specific buildings -- see the building_height.height module "
                "docstring's \"Negative heights\" section.",
                UserWarning,
            )
        result.loc[implausible, "building_height"] = np.nan

    return result
