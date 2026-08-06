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

import geopandas as gpd
import numpy as np

from .. import defaults
from .._osm import sample_points_along_lines
from .._raster import projected_bounds, resolution_to_shape, resolve_nodata, sample_raster
from ._building_mask import rasterize_building_values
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
    """One robust ground elevation per footprint, from its own ring, or NaN if unreliable."""
    all_footprints_union = footprints.geometry.union_all()
    rings = footprints.geometry.buffer(outer_buffer).difference(footprints.geometry.buffer(inner_buffer))
    rings = gpd.GeoSeries(rings, crs=footprints.crs).difference(all_footprints_union)

    def reduce(pixels):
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
    """Seed points along each footprint's boundary, carrying that building's own elevation."""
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
    smooth: bool = defaults.DTM.SMOOTH,
    smoothing_sigma: float = defaults.DTM.SMOOTHING_SIGMA,
    nodata: float = defaults.DTM.NODATA,
    area_of_interest: gpd.GeoSeries | None = None,
    return_points: bool = False,
) -> np.ndarray:
    """Compute a DTM from each building's own footprint-ring ground elevation.

    See the module docstring for the full methodology.

    Args:
        dsm_path: Path to the DSM raster.
        footprints: Building footprint polygons. Mandatory for this method
            (unlike :func:`building_height.dtm.streets.from_streets` and
            :func:`building_height.dtm.statistics.from_statistics`, where
            they are optional).
        resolution: ``(x, y)`` output resolution in metres.
        outer_buffer: Outer radius (metres) of the ring sampled around each footprint.
        inner_buffer: Inner radius (metres) of the ring, kept off the wall itself.
        percentile: Percentile (0-100) of each building's ring pixels taken
            as its ground elevation.
        min_valid_fraction: Minimum fraction of a building's ring that must
            be valid (not nodata, not another building) for it to get its
            own ground elevation.
        boundary_point_spacing: Spacing (metres) of the seed points sampled
            along each footprint's boundary that feed the between-buildings
            interpolation.
        max_gradient: Maximum accepted local slope (elevation units per metre)
            for a between-buildings interpolation seed to be trusted.
        smooth: Whether to Gaussian-smooth the between-buildings interpolation
            before footprint pixels are stamped back on top.
        smoothing_sigma: Gaussian smoothing sigma/radius in metres.
        nodata: Nodata sentinel used both to read the DSM and to fill the output.
        area_of_interest: Optional area restricting where the DTM is computed
            (defaults to the DSM's own extent).
        return_points: If ``True``, also return the per-building boundary
            seed points that fed the between-buildings interpolation (e.g.
            for plotting/QA), as a ``geopandas.GeoDataFrame`` with a ``height`` column.

    Returns:
        A 2-D ``numpy.ndarray`` DTM raster, with ``nodata`` outside the
        interpolated area; if ``return_points`` is ``True``, a ``(dtm, points)`` tuple.

    Raises:
        ValueError: If ``footprints`` is ``None`` or empty.
    """
    if footprints is None or len(footprints) == 0:
        raise ValueError("from_buildings requires non-empty footprints.")

    nodata = resolve_nodata(dsm_path, nodata)
    img_bounds = projected_bounds(dsm_path, area_of_interest)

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
