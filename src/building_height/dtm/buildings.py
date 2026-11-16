"""DTM method C: per-building footprint-ring ground detection.

Unlike methods A and B, this method requires ``footprints`` -- it uses each
building's own footprint as the unit of ground estimation, rather than
sampling streets or a location-agnostic grid:

1. For every footprint, build a ring: the footprint buffered outward by
   ``outer_buffer`` minus the footprint buffered outward by ``inner_buffer``
   (``inner_buffer < outer_buffer``, so the ring sits just off the wall --
   clear of eaves, cast shadows and mixed pixels -- out to a reasonable
   "this is still this building's immediate surroundings" distance). Pixels
   belonging to *any other* footprint are also removed from the ring, so a
   building's own ground estimate is never contaminated by a neighbour's roof.
2. Sample the DSM in that ring and take a robust low percentile (default the
   5th, exactly as method B's rationale: low enough to sit below clutter,
   high enough not to chase one noisy pixel) as that specific building's own
   ground elevation.
3. That elevation is written into **every pixel of that building's own
   footprint**, exactly (:func:`building_height.dtm._building_mask.rasterize_building_values`)
   -- not a TIN-interpolated approximation of it, since it is already a
   direct, local measurement for that exact footprint.
4. For the gaps *between* buildings (streets, yards, anywhere outside every
   footprint), the same elevation is also attached to a handful of points
   sampled along each footprint's boundary (``boundary_point_spacing`` apart
   -- several points per building so its actual shape, not just its
   centroid, participates in the triangulation) and handed to the shared
   gradient-rejection / TIN-interpolation back end
   (:mod:`building_height.dtm._refine`), the same one methods A and B use.
   The footprint-interior pixels from step 3 are then stamped back on top of
   that interpolated raster, so every building shows its own exact value
   rather than a blend with its neighbours' interpolated surface near its edges.
"""

from __future__ import annotations

import os
import tempfile

import geopandas as gpd
import numpy as np

from .. import defaults
from .._osm import sample_points_along_lines
from .._raster import projected_bounds, resolution_to_shape, resolve_nodata, sample_raster
from ._building_mask import rasterize_building_values
from ._depressions import write_depression_free_dsm
from ._refine import refine_and_interpolate


def _building_ground_elevations(
    dsm_path: str,
    footprints: gpd.GeoDataFrame,
    resolution: tuple[float, float],
    outer_buffer: float,
    inner_buffer: float,
    percentile: float,
    min_valid_fraction: float,
    nodata: float,
) -> np.ndarray:
    """One robust ground elevation per footprint, from its own ring, or NaN if unreliable.

    Args:
        dsm_path (str): Path to the DSM raster.
        footprints (gpd.GeoDataFrame): Building footprints (projected CRS).
        resolution (tuple[float, float]): ``(x, y)`` pixel size in metres.
        outer_buffer (float): Outer ring radius in metres.
        inner_buffer (float): Inner ring radius in metres.
        percentile (float): Percentile (0-100) of ring pixels taken as ground.
        min_valid_fraction (float): Minimum valid fraction of ring pixels.
        nodata (float): DSM nodata value.

    Returns:
        np.ndarray: One elevation per footprint (``NaN`` if unreliable).
    """
    all_footprints_union = footprints.geometry.union_all()
    rings = footprints.geometry.buffer(outer_buffer).difference(footprints.geometry.buffer(inner_buffer))
    rings = gpd.GeoSeries(rings, crs=footprints.crs).difference(all_footprints_union)

    def reduce(pixels):
        """Ring pixel closest to the ``percentile``, or ``NaN`` if too few are valid.

        Args:
            pixels (np.ndarray | None): ``(bands, rows, cols)`` window, ``None`` if empty.

        Returns:
            float: Ground elevation of the ring.
        """
        if pixels is None:
            return np.nan
        values = pixels[0, :, :]
        valid = values[(values != nodata) & ~np.isnan(values)]
        if len(valid) < min_valid_fraction * values.size:
            return np.nan
        target = np.percentile(valid, percentile)
        return float(valid[np.argmin(np.abs(valid - target))])

    elevations = sample_raster(dsm_path, rings, resolution=resolution, crop=True, nodata=nodata, function=reduce)
    return elevations.to_numpy(dtype=np.float64)


def _boundary_seed_points(footprints: gpd.GeoDataFrame, elevations: np.ndarray, spacing: float) -> gpd.GeoDataFrame:
    """Seed points along each footprint's boundary, carrying that building's own elevation.

    Args:
        footprints (gpd.GeoDataFrame): Building footprints.
        elevations (np.ndarray): One ground elevation per footprint.
        spacing (float): Distance (metres) between boundary points.

    Returns:
        gpd.GeoDataFrame: Points with a ``height`` column.
    """
    rows = []
    for geometry, elevation in zip(footprints.geometry, elevations):
        if np.isnan(elevation):
            continue
        boundary_points = sample_points_along_lines(gpd.GeoSeries([geometry.boundary], crs=footprints.crs), spacing)
        if len(boundary_points) == 0:
            boundary_points = gpd.GeoSeries([geometry.centroid], crs=footprints.crs)
        for point in boundary_points:
            rows.append({"geometry": point, "height": elevation})

    return gpd.GeoDataFrame(rows, geometry="geometry", crs=footprints.crs) if rows else gpd.GeoDataFrame({"height": []}, geometry=[], crs=footprints.crs)


def from_buildings(
    dsm_path: str,
    footprints: gpd.GeoDataFrame,
    resolution: tuple[float, float] = defaults.DTM.RESOLUTION,
    outer_buffer: float = defaults.DTMBuildings.OUTER_BUFFER,
    inner_buffer: float = defaults.DTMBuildings.INNER_BUFFER,
    percentile: float = defaults.DTMBuildings.PERCENTILE,
    min_valid_fraction: float = defaults.DTMBuildings.MIN_VALID_FRACTION,
    boundary_point_spacing: float = defaults.DTMBuildings.BOUNDARY_POINT_SPACING,
    max_gradient: float = defaults.DTM.MAX_GRADIENT,
    max_depression_depth: float | None = defaults.DTM.MAX_DEPRESSION_DEPTH,
    smooth: bool = defaults.DTM.SMOOTH,
    smoothing_sigma: float = defaults.DTM.SMOOTHING_SIGMA,
    nodata: float = defaults.DTM.NODATA,
    area_of_interest: gpd.GeoSeries | None = None,
    return_points: bool = False,
) -> np.ndarray | tuple[np.ndarray, gpd.GeoDataFrame]:
    """Compute a DTM from each building's own footprint-ring ground elevation.

    See the module docstring for the full methodology.

    Args:
        dsm_path (str): Path to the DSM raster.
        footprints (gpd.GeoDataFrame): Building footprint polygons (mandatory).
        resolution (tuple[float, float]): ``(x, y)`` output resolution in metres.
        outer_buffer (float): Outer radius (metres) of the ring sampled around each footprint.
        inner_buffer (float): Inner radius (metres) of the ring, kept off the wall itself.
        percentile (float): Percentile (0-100) of each building's ring pixels taken
            as its ground elevation.
        min_valid_fraction (float): Minimum fraction of a building's ring that must
            be valid (not nodata, not another building).
        boundary_point_spacing (float): Spacing (metres) of the boundary seed points
            feeding the between-buildings interpolation.
        max_gradient (float): Maximum accepted local slope (elevation units per metre)
            for a between-buildings seed.
        max_depression_depth (float | None): Closed DSM depressions deeper than this
            (metres) are removed before sampling (see
            :mod:`building_height.dtm._depressions`); ``None`` disables it.
        smooth (bool): Whether to Gaussian-smooth the between-buildings interpolation.
        smoothing_sigma (float): Gaussian smoothing sigma in metres.
        nodata (float): Nodata sentinel used to read the DSM and fill the output.
        area_of_interest (gpd.GeoSeries | None): Optional area restricting where the
            DTM is computed (defaults to the DSM extent).
        return_points (bool): If ``True``, also return the boundary seed points
            (with a ``height`` column).

    Returns:
        np.ndarray: The DTM, ``nodata`` outside the interpolated area; a
            ``(dtm, points)`` tuple if ``return_points`` is ``True``.

    Raises:
        ValueError: If ``footprints`` is ``None`` or empty, or no building
            yields a reliable ground elevation.
    """
    if footprints is None or len(footprints) == 0:
        raise ValueError("from_buildings requires non-empty footprints.")

    nodata = resolve_nodata(dsm_path, nodata)
    img_bounds = projected_bounds(dsm_path, area_of_interest)
    # Excavations/basements/pools must never be read as ground: sample a
    # working copy of the DSM with deep closed depressions set to nodata.
    _workdir = None
    if max_depression_depth is not None:
        _workdir = tempfile.TemporaryDirectory()
        if nodata is None or np.isnan(nodata):
            nodata = -32767.0
        cleaned = os.path.join(_workdir.name, "dsm_without_depressions.tif")
        write_depression_free_dsm(dsm_path, cleaned, img_bounds, resolution, nodata, max_depression_depth, footprints)
        dsm_path = cleaned

    utm_footprints = gpd.GeoDataFrame(geometry=footprints.geometry.values, crs=footprints.crs).to_crs(img_bounds.crs)

    elevations = _building_ground_elevations(
        dsm_path, utm_footprints, resolution, outer_buffer, inner_buffer, percentile, min_valid_fraction, nodata
    )
    if np.isnan(elevations).all():
        raise ValueError("No building yielded a reliable ground elevation; relax min_valid_fraction/percentile or check footprints.")

    seed_points = _boundary_seed_points(utm_footprints, elevations, boundary_point_spacing)

    shape = resolution_to_shape(img_bounds, resolution)
    dtm, refined_points = refine_and_interpolate(
        seed_points, img_bounds, resolution, max_gradient, nodata, smooth, smoothing_sigma,
        neighbor_search_radius=boundary_point_spacing * defaults.DTM.NEIGHBOR_SEARCH_FACTOR,
    )

    building_values = rasterize_building_values(utm_footprints.geometry, elevations, img_bounds, shape)
    stamped = ~np.isnan(building_values)
    dtm[stamped] = building_values[stamped]

    return (dtm, refined_points) if return_points else dtm
