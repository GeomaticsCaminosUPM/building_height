"""DTM method A: ground-elevation seeding from OpenStreetMap street centerlines.

Streets are almost always at ground level and are one of the most complete
vector layers available worldwide via OpenStreetMap. This method:

1. Downloads the local OSM street network intersecting the DSM extent
   (:func:`building_height._osm.download_streets`, itself backed by a direct
   OSM API extract rather than the Overpass API).
2. Samples points every ``sampling_distance`` pixels along the streets
   (:func:`building_height._osm.sample_points_along_lines`), and restricts
   sampling to within ``street_buffer`` metres of a street centerline -- a
   street has real width, so this is never allowed to collapse to the
   zero-width centerline itself.
3. At each point, reads a local DSM neighbourhood and picks the elevation of
   its lowest significant histogram mode
   (:func:`building_height.dtm._seeds.lowest_significant_mode`), which is
   robust to streets being partly occluded by parked cars, trees or bridges.
4. Building footprints (if given) are buffered and excluded before sampling
   (:func:`building_height._geometry.exclude_buildings`) so that street
   segments running alongside a building wall never pick up eave/wall pixels
   -- and, separately, no sample *point* itself is ever allowed to fall
   inside a footprint (regardless of ``buffer``), guarding against street
   geometry that happens to run across/through a mapped building (bad OSM
   digitization, a real archway/tunnel, a footprint overlapping the
   right-of-way).
5. Hands the surviving seed points to the shared gradient-rejection /
   TIN-interpolation back end (:mod:`building_height.dtm._refine`).
"""

from __future__ import annotations

import geopandas as gpd

from .. import defaults
from .._geometry import exclude_buildings
from .._osm import download_streets, sample_points_along_lines
from .._raster import iter_windows, projected_bounds, raster_bounds, resolve_nodata
from ._refine import refine_and_interpolate
from ._seeds import lowest_significant_mode


def from_streets(
    dsm_path: str,
    resolution: tuple[float, float] = defaults.DTM.RESOLUTION,
    footprints: gpd.GeoSeries | None = None,
    buffer: float = defaults.Exclusion.BUILDING_BUFFER,
    sampling_distance: float = defaults.DTMStreets.SAMPLING_DISTANCE,
    street_buffer: float = defaults.DTMStreets.STREET_BUFFER,
    min_valid_fraction: float = defaults.DTMStreets.MIN_VALID_FRACTION,
    max_gradient: float = defaults.DTM.MAX_GRADIENT,
    smooth: bool = defaults.DTM.SMOOTH,
    smoothing_sigma: float = defaults.DTM.SMOOTHING_SIGMA,
    nodata: float = defaults.DTM.NODATA,
    area_of_interest: gpd.GeoSeries | None = None,
    network_type: str = defaults.DTMStreets.NETWORK_TYPE,
    osm_extract_path: str | None = None,
    return_points: bool = False,
) -> "object":
    """Compute a DTM by sampling ground elevation along OSM streets.

    Args:
        dsm_path: Path to the DSM raster.
        resolution: ``(x, y)`` output resolution in metres.
        footprints: Building footprints to exclude from ground sampling.
        buffer: Distance (metres) added around every footprint before excluding it.
        sampling_distance: Spacing, in pixels of ``resolution``, between street
            sample points and the radius of the DSM neighbourhood read at each.
        street_buffer: Half-width (metres) given to street centerlines when
            restricting sampling to actual street surface, floored so a real
            street is never treated as narrower than this regardless of
            ``resolution`` (a street has real width, unlike its centerline).
        min_valid_fraction: Minimum fraction of a sample window's *own actual
            area* (the search circle intersected with the street ribbon, not
            the full circle -- a street is narrow, so most of the circle is
            never street surface at all) that must be valid, non-occluded DSM
            data for that window to yield a ground reading.
        max_gradient: Maximum accepted local slope (elevation units per metre)
            for a ground sample to be trusted.
        smooth: Whether to Gaussian-smooth the final DTM.
        smoothing_sigma: Gaussian smoothing sigma/radius in metres.
        nodata: Nodata sentinel used both to read the DSM and to fill the output.
        area_of_interest: Optional area restricting where the DTM is computed
            (defaults to the DSM's own extent).
        network_type: OSM street network type (default ``"drive"``).
        osm_extract_path: Optional path to reuse/write the raw OSM XML
            extract downloaded for the street network, see
            :func:`building_height._osm.download_osm_extract`. Defaults to
            a deterministically-named file in the system temp directory.
        return_points: If ``True``, also return the ground seed points that
            survived filtering and fed the final interpolation (e.g. for
            plotting/QA), as a ``geopandas.GeoDataFrame`` with a ``height`` column.

    Returns:
        A 2-D ``numpy.ndarray`` DTM raster, with ``nodata`` outside the
        interpolated area; if ``return_points`` is ``True``, a ``(dtm, points)`` tuple.
    """
    nodata = resolve_nodata(dsm_path, nodata)
    multiply = 4

    img_bounds = projected_bounds(dsm_path, area_of_interest)

    streets = download_streets(raster_bounds(dsm_path), network_type=network_type, osm_extract_path=osm_extract_path)
    streets = streets[streets.intersects(img_bounds.to_crs(streets.crs).union_all())]
    streets = streets.to_crs(streets.estimate_utm_crs())

    points = gpd.GeoDataFrame(geometry=sample_points_along_lines(streets, max(resolution) * sampling_distance))

    if footprints is not None and len(footprints) > 0:
        # Guaranteed regardless of `buffer`: a sample point exactly on a
        # footprint (bad OSM digitization, an archway/tunnel, overlapping
        # geometry) must never become a ground seed, even if its search
        # window would otherwise still find enough street surface around it.
        on_building = points.geometry.intersects(footprints.to_crs(points.crs).union_all())
        points = points.loc[~on_building.to_numpy()]

    search_radius = max(resolution) * sampling_distance * multiply
    point_windows = points.geometry.to_crs(points.estimate_utm_crs()).buffer(search_radius)
    street_width = max(street_buffer, max(resolution))
    point_windows = point_windows.intersection(streets.to_crs(point_windows.crs).buffer(street_width).union_all())
    point_windows = exclude_buildings(point_windows, footprints, buffer=buffer)

    keep = ~point_windows.is_empty
    points, point_windows = points[keep], point_windows[keep]

    # Each window's own area (search circle *intersected with the street
    # ribbon*) varies a lot from point to point -- a straight, wide avenue
    # gives a much bigger window than a narrow alley -- so the valid-pixel
    # requirement has to scale with that actual area, not a fixed estimate
    # based on the search circle alone (which is mostly not street surface).
    pixel_area = resolution[0] * resolution[1]
    min_valid_counts = (point_windows.area / pixel_area * min_valid_fraction).to_numpy()

    windows = iter_windows(dsm_path, point_windows, all_touched=True, crop=True, resolution=resolution, nodata=nodata)
    heights = [
        lowest_significant_mode(w[0, :, :], nodata, min_valid_count=min_valid_counts[i], max_flat_range=max(resolution) * 10) if w is not None else None
        for i, w in enumerate(windows)
    ]
    points["height"] = heights
    points = points.loc[points["height"].notna()]

    seed_spacing = max(resolution) * sampling_distance
    dtm, refined_points = refine_and_interpolate(
        points, img_bounds, resolution, max_gradient, nodata, smooth, smoothing_sigma,
        neighbor_search_radius=seed_spacing * defaults.DTM.NEIGHBOR_SEARCH_FACTOR,
    )
    return (dtm, refined_points) if return_points else dtm
