"""Centralized default parameter values for every public function in this package.

Every tunable parameter exposed by :mod:`building_height` has its default
defined *here*, once, and every function signature simply reads
``defaults.<Group>.<NAME>`` as its default value. This keeps the numbers a
user is most likely to want to tune (buffers, thresholds, sampling
resolutions) discoverable in a single place, while still letting any caller
override a single parameter per-call without touching this file.

To change a default package-wide (e.g. for a whole processing run), either
pass the parameter explicitly at each call site or monkey-patch the relevant
class attribute here before importing the functions that use it, e.g.::

    from building_height import defaults
    defaults.Exclusion.BUILDING_BUFFER = 5.0

Groups
------
- :class:`Exclusion` -- how far from a building footprint to stay when
  sampling "ground"/"street" pixels.
- :class:`DTM` -- shared by all terrain-extraction methods.
- :class:`DTMStreets` -- method-A (OSM streets) specific.
- :class:`DTMStatistics` -- method-B (sliding-window percentile) specific.
- :class:`DTMBuildings` -- method-C (per-building footprint ring) specific.
- :class:`Height` -- building height / roof / ground elevation estimation.
- :class:`RoofParts` -- roof segmentation into structural parts.
- :class:`RoofGradient` -- per-part and whole-roof inclination/pitch classification.
- :class:`Surroundings` -- street/local terrain gradient around a building.
"""

from __future__ import annotations


class Exclusion:
    """Building-footprint exclusion buffer shared by the DTM and surroundings modules."""

    BUILDING_BUFFER: float = 10.0
    """Distance (metres) added around every footprint before excluding it from ground sampling."""


class DTM:
    """Parameters shared by both :mod:`building_height.dtm` methods."""

    RESOLUTION: tuple[float, float] = (1.0, 1.0)
    MAX_GRADIENT: float = 2.0
    """Maximum accepted local slope for a ground seed, elevation units per
    metre. Deliberately generous (2.0 ~ 63 degrees): the goal of this check is
    only to catch genuinely broken seeds (on a wall, a cliff edge, a bad
    pixel), not to reject real-but-steep terrain -- rejecting too eagerly
    starves the interpolator of points it needs."""
    NEIGHBOR_SEARCH_FACTOR: float = 6.0
    """Neighbour-gradient rejection (:mod:`building_height.dtm._refine`) only
    ever looks at neighbours within ``NEIGHBOR_SEARCH_FACTOR`` times a
    method's typical seed spacing; a point with no neighbour that close is
    dropped as unverifiable. Kept generous so realistically-sparse seed
    layouts still get most of their points through."""
    SMOOTH: bool = True
    SMOOTHING_SIGMA: float = 100.0
    NODATA: float | None = None
    """``None`` means auto-resolve per raster: metadata nodata if set, else inferred (see
    :func:`building_height._raster.resolve_nodata`), with a warning when inferred."""


class DTMStreets:
    """Parameters specific to :func:`building_height.dtm.streets.from_streets`."""

    SAMPLING_DISTANCE: float = 50.0
    """Spacing (pixels of `resolution`) between street sample points. Halved
    from an earlier, stricter default so more candidate ground points are
    generated in the first place."""
    MIN_VALID_FRACTION: float = 0.1
    """Minimum fraction of a sample window's pixels that must be valid,
    non-occluded DSM data for that window to yield a ground reading at all."""
    NETWORK_TYPE: str = "drive"
    STREET_BUFFER: float = 3.0
    """Minimum half-width (metres) given to street centerlines when restricting
    DSM sampling to actual street surface -- a real street is not a
    zero-width line, so this is never allowed to shrink below a real street's
    plausible minimum width regardless of the DSM's resolution."""


class DTMStatistics:
    """Parameters specific to :func:`building_height.dtm.statistics.from_statistics`.

    Method B splits the DSM into a grid of square chunks and takes a robust
    low percentile of each chunk's (building-excluded) pixels as its ground
    seed -- see the module docstring for why this footprint-independent,
    per-chunk approach was chosen over a purely morphological filter."""

    CHUNK_SIZE: float = 200.0
    """Side length (metres) of the square window each ground seed's
    percentile is computed over."""
    STRIDE: float = 100.0
    """Spacing (metres) between consecutive chunk windows; smaller than
    `CHUNK_SIZE` by design, so consecutive windows overlap and seeds come out
    roughly `STRIDE` apart while each individual seed still gets a full
    `CHUNK_SIZE`-wide neighbourhood of pixels to compute its percentile from."""
    PERCENTILE: float = 5.0
    """Percentile of each chunk's (building-excluded) valid pixels taken as
    its ground elevation -- low enough to sit below vegetation/roof canopy
    without needing a footprint to explain what's tall, but high enough to
    not just chase the single lowest (possibly noisy) pixel."""
    MIN_VALID_FRACTION: float = 0.02
    """Minimum fraction of a chunk's pixels that must be valid, non-building
    DSM data for that chunk to yield a ground seed at all."""


class DTMBuildings:
    """Parameters specific to :func:`building_height.dtm.buildings.from_buildings`.

    Method C requires footprints: for each building, the ring between an
    outer and an inner buffer around its footprint is sampled for a robust
    ground elevation (as in method B), which is then written into every pixel
    of that specific building's own footprint; gaps between buildings are
    filled the same way as the other methods (TIN interpolation + nearest-fill)."""

    OUTER_BUFFER: float = 10.0
    """Outer radius (metres) of the ring sampled around each footprint."""
    INNER_BUFFER: float = 2.0
    """Inner radius (metres) of the ring sampled around each footprint --
    kept off the wall itself (eaves, cast shadows, mixed pixels)."""
    PERCENTILE: float = 5.0
    """Percentile of a building's ring pixels taken as its ground elevation,
    same rationale as :attr:`DTMStatistics.PERCENTILE`."""
    MIN_VALID_FRACTION: float = 0.1
    """Minimum fraction of a building's ring that must be valid, other-building-free
    DSM data for that building to get its own ground elevation at all."""
    BOUNDARY_POINT_SPACING: float = 5.0
    """Spacing (metres) of the seed points sampled along each footprint's
    boundary (all carrying that building's own ring elevation) that feed the
    shared TIN-interpolation back end for the *between-buildings* gaps --
    several points per building shape this properly instead of collapsing
    every footprint, however large or oddly shaped, to a single centroid."""


class Height:
    """Parameters for :mod:`building_height.height`."""

    EDGE_BUFFER: float = 1.5
    GROUND_BUFFER: float = 3.0
    MIN_PIXEL_FRACTION: float = 0.05
    HISTOGRAM_BINS: int = 10
    MIN_HEIGHT: float | None = 0.0
    """Heights below this are physically implausible and set to NaN instead
    of returned as-is; see :func:`building_height.height.building_height`."""


class RoofParts:
    """Parameters for :mod:`building_height.roof_parts`."""

    EDGE_BUFFER: float = 1.0
    GRADIENT_THRESHOLD_K: float = 3.0
    MIN_GRADIENT_THRESHOLD: float = 0.3
    MIN_AREA_FRACTION: float = 0.03


class RoofGradient:
    """Parameters for :mod:`building_height.roof_gradient`."""

    EDGE_BUFFER: float = 1.0
    FLAT_GRADIENT_THRESHOLD: float = 0.15
    MIN_DIRECTION_GRADIENT: float = 0.15
    MIN_PEAK_AREA_FRACTION: float = 0.15
    OPPOSITE_TOLERANCE_DEG: float = 25.0
    MAX_GAP_DEG: float = 130.0
    HISTOGRAM_BINS: int = 36


class Surroundings:
    """Parameters for :mod:`building_height.surroundings`."""

    RING_BUFFER: float = 10.0
    EXCLUDE_BUFFER: float = 2.0
    SEARCH_RADIUS: float = 30.0
    STREET_BUFFER: float = 5.0
    OUTLIER_SIGMA: float = 2.0
    NETWORK_TYPE: str = "drive"
