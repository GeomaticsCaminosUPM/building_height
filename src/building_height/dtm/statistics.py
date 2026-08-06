"""DTM method B: per-chunk low-percentile ground detection from DSM statistics alone.

Where no reliable street layer is available (or a purely data-driven check is
wanted), this method needs no external vector data at all -- unlike a purely
morphological approach (a greyscale opening that only removes objects
narrower than its largest window), it makes no attempt to *classify*
individual pixels as ground/non-ground. Instead it slides a ``chunk_size``-metre
square window across the DSM every ``stride`` metres (``stride`` smaller than
``chunk_size`` -- by default a 200 m window every 100 m -- so consecutive
windows overlap, decoupling seed spacing from the window size a percentile
needs to be statistically meaningful; see :mod:`building_height.dtm._chunk_grid`)
and, from each window's valid pixels, takes a robust low percentile (default
the 5th) as that window's ground elevation -- low enough to usually sit below
vegetation canopy or an unmapped building's roof without needing to know what
those pixels are, as long as *some* fraction of the window is genuinely bare
ground. This is what makes the method robust specifically where a
window-based morphological filter struggles: dense vegetation clumps and
buildings *without* a mapped footprint are both just "whatever is elevated in
this window", with no minimum-object-width assumption to violate.

If ``footprints`` are given, they are excluded from every window (dilated by
``buffer``, :mod:`building_height.dtm._building_mask`) *before* the
percentile is computed, exactly like :mod:`building_height.dtm.streets` --
this is on top of, not instead of, the percentile's own robustness to
unmapped obstructions, and further re-applied at full vector precision after
seed extraction (:func:`building_height._geometry.exclude_buildings`).

Each window yields at most one seed (duplicate pixel picks from overlapping
windows are merged), so seeds come out roughly ``stride`` metres apart, with
no blind spots tied to street coverage. Seeds are handed to the same shared
gradient-rejection / TIN-interpolation back end used by
:func:`building_height.dtm.streets.from_streets` (:mod:`building_height.dtm._refine`).
"""

from __future__ import annotations

import geopandas as gpd
import numpy as np

from .. import defaults
from .._geometry import exclude_buildings
from .._raster import projected_bounds, resolution_to_shape, resolve_nodata, sample_raster
from ._building_mask import rasterize_building_mask
from ._chunk_grid import chunk_percentile_points
from ._refine import refine_and_interpolate


def from_statistics(
    dsm_path: str,
    resolution: tuple[float, float] = defaults.DTM.RESOLUTION,
    footprints: gpd.GeoSeries | None = None,
    buffer: float = defaults.Exclusion.BUILDING_BUFFER,
    chunk_size: float = defaults.DTMStatistics.CHUNK_SIZE,
    stride: float = defaults.DTMStatistics.STRIDE,
    percentile: float = defaults.DTMStatistics.PERCENTILE,
    min_valid_fraction: float = defaults.DTMStatistics.MIN_VALID_FRACTION,
    max_gradient: float = defaults.DTM.MAX_GRADIENT,
    smooth: bool = defaults.DTM.SMOOTH,
    smoothing_sigma: float = defaults.DTM.SMOOTHING_SIGMA,
    nodata: float = defaults.DTM.NODATA,
    area_of_interest: gpd.GeoSeries | None = None,
    return_points: bool = False,
) -> np.ndarray:
    """Compute a DTM by taking a low elevation percentile per grid chunk.

    See the module docstring for the full methodology.

    Args:
        dsm_path: Path to the DSM raster.
        resolution: ``(x, y)`` output resolution in metres.
        footprints: Building footprints to exclude from every chunk before
            computing its percentile, and from the resulting seed points.
        buffer: Distance (metres) added around every footprint before excluding it.
        chunk_size: Side length (metres) of each square window a percentile
            is computed over.
        stride: Spacing (metres) between consecutive window origins; smaller
            than ``chunk_size`` so windows overlap and seeds come out roughly
            ``stride`` apart while each still gets a full ``chunk_size``-wide
            neighbourhood of pixels for its percentile.
        percentile: Percentile (0-100) of each chunk's valid pixels taken as its seed.
        min_valid_fraction: Minimum fraction of a chunk's pixels that must be
            valid for it to yield a seed.
        max_gradient: Maximum accepted local slope (elevation units per metre)
            for a ground sample to be trusted.
        smooth: Whether to Gaussian-smooth the final DTM.
        smoothing_sigma: Gaussian smoothing sigma/radius in metres.
        nodata: Nodata sentinel used both to read the DSM and to fill the output.
        area_of_interest: Optional area restricting where the DTM is computed
            (defaults to the DSM's own extent).
        return_points: If ``True``, also return the ground seed points that
            survived filtering and fed the final interpolation (e.g. for
            plotting/QA), as a ``geopandas.GeoDataFrame`` with a ``height`` column.

    Returns:
        A 2-D ``numpy.ndarray`` DTM raster, with ``nodata`` outside the
        interpolated area; if ``return_points`` is ``True``, a ``(dtm, points)`` tuple.
    """
    nodata = resolve_nodata(dsm_path, nodata)
    img_bounds = projected_bounds(dsm_path, area_of_interest)

    shape = resolution_to_shape(img_bounds, resolution)
    dsm = np.asarray(sample_raster(dsm_path, None, resolution=resolution, shape=shape))[0].astype(np.float64)
    valid = (dsm != nodata) & ~np.isnan(dsm)

    building_mask = rasterize_building_mask(footprints, img_bounds, shape, buffer)
    valid = valid & ~building_mask

    points = chunk_percentile_points(dsm, valid, img_bounds, resolution, chunk_size, stride, percentile, min_valid_fraction)
    point_geom = exclude_buildings(points.buffer(max(resolution)), footprints, buffer=buffer)
    points = points.loc[~point_geom.is_empty].reset_index(drop=True)

    if len(points) < 3:
        raise ValueError("Not enough valid chunks to build a DTM; reduce chunk_size or min_valid_fraction.")

    dtm, refined_points = refine_and_interpolate(
        points, img_bounds, resolution, max_gradient, nodata, smooth, smoothing_sigma,
        neighbor_search_radius=stride * defaults.DTM.NEIGHBOR_SEARCH_FACTOR,
    )
    return (dtm, refined_points) if return_points else dtm
