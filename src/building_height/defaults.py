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
- :class:`DTMStreets` -- method 1 (OSM streets) specific.
- :class:`DTMStatistics` -- method 2 (moving-window percentile) specific.
- :class:`DTMGlobal` -- method 4 (global DTM) specific.
- :class:`DTMFilter` -- shared by the ground filters below.
- :class:`DTMMorphology`, :class:`DTMCloth`, :class:`DTMProgressiveTIN`, :class:`DTMWatershed`,
  :class:`DTMBulldozer` -- one per ground filter.
- :class:`DTMBuildings` -- method 3 (per-building footprint ring) specific.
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
    MAX_DEPRESSION_DEPTH: float | None = 2.0
    """Closed DSM depressions deeper than this (metres) -- excavations,
    basements, pools -- are never used as ground by the DSM-based methods
    (see :mod:`building_height.dtm._depressions`). ``None`` disables it."""
    SMOOTH: bool = True
    SMOOTHING_SIGMA: float = 10.0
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
    SEARCH_RADIUS: float | None = 25.0
    """Radius (metres) of the street-surface window read around each sample
    point. Small enough that the street does not change elevation much
    inside it (a 200 m window on a 2 % street spans 8 m)."""
    STREET_BUFFER: float = 3.0
    """Minimum half-width (metres) given to street centerlines when restricting
    DSM sampling to actual street surface -- a real street is not a
    zero-width line, so this is never allowed to shrink below a real street's
    plausible minimum width regardless of the DSM's resolution."""


class DTMStatistics:
    """Parameters specific to :func:`building_height.dtm.statistics.from_statistics` (method 2).

    Method 2 takes, around every pixel, a low percentile of all valid DSM
    pixels within a ``WINDOW_SIZE`` square window -- see the module
    docstring for the exact, binned moving-percentile algorithm."""

    WINDOW_SIZE: float = 60.0
    """Side length (metres) of the square window centred on each pixel. A larger window reads
    ground from further down a slope. Without footprints it must be larger than the largest building."""
    PERCENTILE: float = 5.0
    """Percentile of each window's valid (non-building) pixels taken as its
    ground elevation -- low enough to sit below roofs, vegetation and cars
    without needing to know what they are, high enough not to chase the
    single lowest (possibly noisy) pixel."""
    BUILDING_BUFFER: float = 2.0
    """Exclusion buffer (metres) around footprints. Smaller than
    :attr:`Exclusion.BUILDING_BUFFER`: the percentile itself is already
    robust to elevated pixels, and in dense neighbourhoods a 10 m buffer
    would remove almost every street pixel."""
    GRID_SPACING: float = 5.0
    """Spacing (metres) at which the window percentile is evaluated before
    bilinear interpolation to every pixel."""
    BIN_WIDTH: float = 0.1
    """Elevation resolution (metres) of the binned percentile."""
    MIN_VALID_FRACTION: float = 0.02
    """Minimum fraction of a window's pixels that must be valid for it to
    yield a ground value (emptier windows are filled from the nearest one)."""
    DETREND_ITERATIONS: int = 1
    """Slope-bias-correction passes (percentile of ``DSM - smoothed trend``)."""
    SMOOTH: bool = True
    SMOOTHING_SIGMA: float = 10.0
    """Light final smoothing (metres); the window percentile is already smooth."""


class DTMGlobal:
    """Parameters specific to :func:`building_height.dtm.global_dtm.from_global` (method 4)."""

    SOURCE: str = "fabdem"
    """Source of ``pygeofeatures.terrain.load``. FABDEM is for non commercial use only (CC BY-NC-SA 4.0)."""

    DOWNLOAD_MARGIN: float = 0.005
    """Degrees of global DEM read around the area, for the resampling."""
    VERTICAL_OFFSET: str | float | None = "auto"
    """``"auto"`` estimates the constant vertical offset between the DSM and
    the global DEM (datum differences); a number is applied as given;
    ``None`` applies no correction."""
    OFFSET_BUILDING_BUFFER: float = 3.0
    """Exclusion buffer (metres) around footprints when estimating the offset."""
    OFFSET_BIN_WIDTH: float = 0.1
    """Histogram bin width (metres) for the offset mode."""
    RESAMPLING: str = "cubic"
    """Resampling used to bring the ~30 m global DEM onto the DSM grid."""


class DTMFilter:
    """Parameters shared by the ground filters (:mod:`building_height.dtm.morphology`, ``cloth``,
    ``progressive_tin``, ``watershed`` and ``bulldozer``)."""

    BUILDING_BUFFER: float = 1.0
    """Exclusion buffer (metres) around footprints. Small, because the filter itself removes what is left."""
    MAX_GAP: float = 100.0
    """Output pixels farther than this (metres) from any DSM data stay without value."""
    SMOOTH: bool = True
    SMOOTHING_SIGMA: float = 3.0
    """Light final smoothing (metres)."""


class DTMMorphology:
    """Parameters of :func:`building_height.dtm.morphology.from_pmf` and ``from_smrf``."""

    MAX_WINDOW: float = 60.0
    """Largest window (metres). It must be wider than the objects to remove."""
    SLOPE: float = 0.15
    """PMF: largest expected terrain slope (rise over run)."""
    SMRF_SLOPE: float = 0.1
    """SMRF: slope that marks an object. Lower removes more."""
    INITIAL_THRESHOLD: float = 0.3
    """PMF: height difference (metres) accepted in the smallest window."""
    MAX_THRESHOLD: float = 1.5
    """PMF: height difference (metres) accepted in the largest windows."""
    ELEVATION_THRESHOLD: float = 0.5
    """SMRF: height (metres) above the provisional surface still taken as ground."""
    ELEVATION_SCALAR: float = 1.25
    """SMRF: extra height accepted per unit of slope of the provisional surface."""


class DTMCloth:
    """Parameters of :func:`building_height.dtm.cloth.from_cloth`."""

    CLOTH_RESOLUTION: float = 2.0
    """Spacing (metres) of the cloth particles."""
    OBJECT_SIZE: float = 60.0
    """Width (metres) of the objects the cloth must bridge."""
    MAX_SAG: float = 4.0
    """How far (metres) the cloth sinks into an object of ``OBJECT_SIZE``. Lower is stiffer, and cuts more of
    the hills."""
    CLASS_THRESHOLD: float = 0.5
    """Distance (metres) to the cloth still taken as ground."""
    ITERATIONS: int = 200
    """Iterations per level, from coarse to fine."""


class DTMProgressiveTIN:
    """Parameters of :func:`building_height.dtm.progressive_tin.from_progressive_tin`."""

    SEED_SPACING: float = 40.0
    """Side (metres) of the cells whose lowest point is a seed. It must be wider than the objects to remove."""
    POINT_SPACING: float = 3.0
    """Spacing (metres) of the candidate points."""
    MAX_DISTANCE: float = 1.0
    """Largest distance (metres) from a candidate to the plane of its triangle."""
    MAX_ANGLE: float = 12.0
    """Largest angle (degrees) between that plane and the lines to the triangle corners."""
    MAX_ITERATIONS: int = 8


class DTMWatershed:
    """Parameters of :func:`building_height.dtm.watershed.from_watershed`."""

    PRESMOOTHING: float = 1.0
    """Gaussian sigma (metres) applied before the segmentation."""
    BIN_WIDTH: float = 0.5
    """Bin (metres) of the height histogram of a segment."""
    HISTOGRAM_SIGMA: float = 1.0
    """Gaussian sigma (metres) of the histogram."""
    MIN_GROUND_SIZE: float = 200.0
    """Ground areas smaller than this (metres) must agree with the larger ones around them."""
    AGREEMENT: float = 0.5
    """Height tolerance (metres) of that check."""
    GROWTH_SLOPE: float = 0.1
    """Ground grows to neighbouring pixels below this slope."""


class DTMBulldozer:
    """Parameters of :func:`building_height.dtm.bulldozer.from_bulldozer`."""

    MAX_OBJECT_SIZE: float = 16.0
    """Width (metres) of the largest object to remove, the default of Bulldozer. Higher cuts more of the hills."""
    MAX_GROUND_SLOPE: float = 20.0
    """Largest expected terrain slope (percent)."""


class DTMBuildings:
    """Parameters specific to :func:`building_height.dtm.buildings.from_buildings`.

    Method C requires footprints: for each building, the ring between an
    outer and an inner buffer around its footprint is sampled for a robust
    ground elevation (as in method B), which is then written into every pixel
    of that specific building's own footprint; gaps between buildings are
    filled the same way as the other methods (TIN interpolation + nearest-fill)."""

    OUTER_BUFFER: float = 20.0
    """Outer radius (metres) of the ring sampled around each footprint.
    20 m rather than 10 m: in dense blocks a 10 m ring minus the neighbouring
    footprints often sees only walled yards, trees and unmapped sheds (in a
    test district, 38 vs 17 implausible <1.5 m heights)."""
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
    STATS_RESOLUTION: tuple[float, float] = (0.5, 0.5)
    """Grid (metres) on which ``DSM - DTM`` is evaluated by
    :func:`building_height.height.height_statistics`."""
    STATS_TILE_SIZE: float = 1000.0
    """Footprints are processed in tiles of this size (metres) so memory
    stays bounded on city-scale datasets."""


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
