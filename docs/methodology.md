# Methodology

Each section below covers one computation offered by the package: the
algorithm, the formulas/thresholds involved, and the default parameters
(all defined in `building_height.defaults`, overridable per call).

Every gradient, buffer and sampling distance is computed in a **projected
(UTM) CRS**, since the DSM may be supplied in a geographic CRS (e.g.
EPSG:4326) where metric operations aren't valid. "Direction" is always a
**compass bearing**: degrees clockwise from north, computed in that
projected CRS.

## Digital Terrain Model (DTM)

Three independent methods estimate ground elevation from the DSM; all three
feed their candidate ground points through a **shared gradient-rejection +
TIN-interpolation back end** (`dtm._refine.refine_and_interpolate`) that
fills the rest of the raster and rejects unreliable seeds before doing so.

### Shared back end: gradient rejection + interpolation

1. **Gradient-based rejection**, run twice at different neighbourhood
   scales: coarse (`k=50` neighbours, catches points near a large
   discontinuity) then fine (`k=10`, catches small-scale noise). A genuine
   ground sample should look locally consistent at both scales. A point is
   rejected if its local gradient magnitude among neighbours exceeds
   `MAX_GRADIENT * min(resolution)`, or if it has no neighbour within
   `neighbor_search_radius = seed_spacing * NEIGHBOR_SEARCH_FACTOR`
   (unverifiable in isolation).
2. **TIN interpolation** (`scipy.interpolate.LinearNDInterpolator`) of the
   survivors, with nearest-neighbour extrapolation
   (`NearestNDInterpolator`) to fill any pixel outside the seeds' convex
   hull.
3. **Post-interpolation check**: any seed sitting where the *interpolated
   surface itself* has an implausibly steep 3×3-pixel patch (symptom of a
   bad or too-sparse nearby seed) is dropped and the surface re-interpolated
   once.
4. **Optional Gaussian smoothing** (`SMOOTHING_SIGMA`, default 100 m),
   using NaN-safe normalized convolution — NaN gaps are filled with 0,
   smoothed, then divided by the smoothed valid-pixel indicator (pixels
   whose smoothed weight falls below `1e-6` are restored to NaN) — so gaps
   don't bleed into real data or vice versa.
5. Remaining NaNs are filled with the resolved `nodata` value.

Raises `ValueError` if fewer than 3 seed points survive gradient
filtering.

Defaults (`defaults.DTM`): `RESOLUTION = (1.0, 1.0)` m,
`MAX_GRADIENT = 2.0` (≈63°, deliberately generous — meant only to catch
broken seeds, not real steep terrain), `NEIGHBOR_SEARCH_FACTOR = 6.0`,
`SMOOTH = True`, `SMOOTHING_SIGMA = 100.0` m, `NODATA = None`
(auto-resolved, see [Nodata resolution](#nodata-resolution)).

### Method A — `dtm.from_streets`

Streets are almost always at ground level and OSM provides near-complete
street coverage, so this method samples the DSM along the real street
network:

1. Download the OSM street network intersecting the DSM extent, via the
   primary OSM API directly (`building_height._osm`), **not** Overpass.
2. Sample points every `SAMPLING_DISTANCE` pixels along each street,
   restricted to within `STREET_BUFFER` metres of its centerline (streets
   are never collapsed to zero-width lines).
3. At each point, read a local DSM neighbourhood and take the elevation of
   its **lowest significant histogram mode** — robust against occlusion by
   parked cars, trees, or bridges passing over the point.
4. If `footprints` are given, they're buffered by `BUILDING_BUFFER` and
   excluded before sampling; any point still falling directly inside a
   footprint is dropped regardless of buffer (guards against bad OSM
   digitization, tunnels/archways, or overlapping geometry).
5. Surviving points feed the shared back end above. The window's own
   actual area (search circle ∩ street ribbon, not the full circle) is
   used when applying `MIN_VALID_FRACTION`, since the searchable area at a
   given point is usually much smaller than a full circle.

Defaults (`defaults.DTMStreets`): `SAMPLING_DISTANCE = 50.0` (pixels),
`MIN_VALID_FRACTION = 0.1`, `NETWORK_TYPE = "drive"`,
`STREET_BUFFER = 3.0` m.

### Method B — `dtm.from_statistics`

Needs no external vector data. Slides a `CHUNK_SIZE`-metre square window
across the DSM every `STRIDE` metres (stride < chunk size, default 200 m
window every 100 m — windows overlap, decoupling seed spacing from window
size). From each window's valid pixels, takes a robust low percentile
(`PERCENTILE`, default 5th) as that window's ground elevation: low enough
to sit below vegetation canopy or an unmapped roof, without needing to
classify individual pixels as ground/non-ground. This is what makes it
robust where a morphological (greyscale-opening) filter fails — dense
vegetation and an unmapped building both just read as "elevated stuff in
this window," with no minimum-object-width assumption required.

If `footprints` are given, they're excluded (dilated by `BUILDING_BUFFER`)
from every window before the percentile is computed, and re-excluded at
full vector precision after seed extraction. Each window contributes at
most one seed (duplicates from overlapping windows merged), so seeds end
up roughly `STRIDE` metres apart, then feed the shared back end. Raises
`ValueError` if fewer than 3 valid chunks remain.

Defaults (`defaults.DTMStatistics`): `CHUNK_SIZE = 200.0` m,
`STRIDE = 100.0` m, `PERCENTILE = 5.0`, `MIN_VALID_FRACTION = 0.02`.

### Method C — `dtm.from_buildings`

Requires `footprints` (mandatory, unlike A/B). Per footprint:

1. Build a thin ring: footprint buffered outward by `OUTER_BUFFER` minus
   footprint buffered outward by `INNER_BUFFER` (inner < outer, keeping the
   ring off the wall/eaves/shadow). Pixels belonging to any *other*
   footprint are also removed.
2. Sample the DSM in the ring and take a robust low percentile
   (`PERCENTILE`, default 5th, same rationale as Method B) as that
   building's own ground elevation.
3. Write that exact elevation into every pixel of that building's own
   footprint — a direct local measurement, not TIN-interpolated.
4. For the gaps *between* buildings, the same per-building elevation is
   attached to points sampled along the footprint boundary
   (`BOUNDARY_POINT_SPACING` apart — several points per building, not just
   its centroid) and fed to the shared gradient-rejection/TIN back end.
   Footprint-interior pixels from step 3 are stamped back on top of the
   interpolated raster afterwards, so each building keeps its own exact
   value regardless of what the interpolation did nearby.

Raises `ValueError` if `footprints` is empty/`None`, or if no building
yields a reliable elevation.

Defaults (`defaults.DTMBuildings`): `OUTER_BUFFER = 10.0` m,
`INNER_BUFFER = 2.0` m, `PERCENTILE = 5.0`, `MIN_VALID_FRACTION = 0.1`,
`BOUNDARY_POINT_SPACING = 5.0` m.

### Nodata resolution

`resolve_nodata()` picks a DSM's nodata value with this priority: an
explicit value passed by the caller > the value declared in the raster's
own metadata > a value inferred from the data itself (with a `UserWarning`
reporting how many pixels/what fraction were affected), used only as a
last resort.

## Building height

```
building_height = roof_elevation - ground_elevation
```

### Roof elevation

Designed to be robust to multi-part roofs, antennas/chimneys, and
edge mixed-pixel contamination:

1. Erode the footprint inward by `EDGE_BUFFER` metres before sampling
   (discards boundary pixels mixed between roof and background).
2. Build a histogram (`HISTOGRAM_BINS` bins) of the surviving pixels' DSM
   values and find local modes via `scipy.signal.find_peaks`.
3. Reject modes not spanning at least `MIN_PIXEL_FRACTION` of sampled
   pixels — antennas, chimneys, and edge noise don't accumulate enough
   pixels to pass this.
4. Take the **highest surviving mode**; roof elevation is the median of
   pixels falling in that histogram bin.

If no mode meets `MIN_PIXEL_FRACTION` but the pixel spread is small
(< 10× the median bin width), falls back to the overall median; otherwise
returns `None` for that building.

### Ground elevation

Median of DTM values in a ring around the footprint
(`footprint.buffer(GROUND_BUFFER)` minus the footprint itself) — sampled
from the ring rather than directly under the building because the DTM has
no real measurement there (it was interpolated across the excluded
footprint area by the DTM step). The ring's median approximates the
elevation at the footprint's perimeter and is robust to sloped terrain.

### Negative heights

A building cannot physically have negative height —
`roof_elevation < ground_elevation` always signals an unreliable upstream
read for that building, not a real result. Two common causes:

- **A bad roof read**: e.g. a small or oddly-shaped footprint where too
  few pixels survive the edge erosion for the histogram-mode logic to be
  trustworthy.
- **DTM interpolation ambiguity**: sparse ground samples straddling a real
  sharp terrain feature (riverbank, bluff, escarpment) can yield an
  implausible interpolated "ground level" for a building sited between
  them — purely from sample spacing, not sample error.

Rather than propagate a physically impossible value downstream,
`building_height` sets any result below `min_height` (including negative
values) to `NaN` and issues a `UserWarning` with the affected count.
Passing `min_height=None` disables this and returns the raw values — used
by the Santo Domingo example's comparison map specifically so negative
results stay visible (highlighted in red) as a QA signal instead of being
hidden.

Defaults (`defaults.Height`): `EDGE_BUFFER = 1.5` m,
`GROUND_BUFFER = 3.0` m, `MIN_PIXEL_FRACTION = 0.05`,
`HISTOGRAM_BINS = 10`, `MIN_HEIGHT = 0.0`.

## Roof segmentation (`roof_parts`)

Segments the DSM inside each footprint into structurally distinct parts
(main volume + annex, stepped massing, independent pitched sections,
etc.), returning one polygon per part with its elevation, gradient
magnitude, and gradient bearing.

The core requirement: a uniformly sloped plane must stay a single part
despite smoothly varying elevation from eave to ridge, while a genuine
structural step (however small) must split into separate parts. Since
clustering directly on elevation can't tell these apart, segmentation
clusters on the local elevation **gradient** instead: a sloped plane has a
continuous, roughly constant gradient field, while a structural
step/ridge/parapet produces a sharp, spatially localized gradient-magnitude
spike.

1. **Gradient field** — per-pixel gradient magnitude and compass bearing;
   nodata gaps are filled from the nearest valid pixel first.
2. **Segmentation** — classify pixels as gradient-continuous vs.
   discontinuous via a statistical MAD-based outlier test on the roof's
   own gradient-magnitude distribution: a pixel is a discontinuity if its
   gradient exceeds `median + GRADIENT_THRESHOLD_K * MAD`, floored at
   `MIN_GRADIENT_THRESHOLD` (protects near-flat roofs from
   over-segmentation by noise). Connected continuous regions become
   candidate parts, grown to cover every pixel; parts smaller than
   `MIN_AREA_FRACTION` of the footprint's valid pixel count are merged
   into their nearest larger neighbour.
3. **Vectorize** — vectorize each surviving label
   (`rasterio.features.shapes`), regularize the polygon toward
   straight/right-angled edges, and summarize the part's median elevation,
   mean gradient magnitude, and magnitude-weighted circular mean gradient
   bearing (its downslope aspect).
4. Streams building-by-building via a generator (`iter_windows`) rather
   than materializing every building's raster window in memory at once —
   keeps peak memory flat at city scale.

Output columns: `building_id`, `geometry`, `height` (median part
elevation), `gradient` (mean gradient magnitude), `direction`
(magnitude-weighted circular mean gradient bearing).

Defaults (`defaults.RoofParts`): `EDGE_BUFFER = 1.0` m,
`GRADIENT_THRESHOLD_K = 3.0`, `MIN_GRADIENT_THRESHOLD = 0.3`,
`MIN_AREA_FRACTION = 0.03`.

## Roof gradient and pitch classification (`roof_gradient`)

- **`median_gradient`** — a simple whole-building steepness index: the
  median DSM gradient magnitude inside the (edge-eroded) footprint.
  Deliberately simple; does not separate structural steps from genuine
  slope the way `roof_parts` does.
- **`part_statistics`** — adds each part's planar `area` to the
  `roof_parts` output table.
- **`classify_roof_direction`** — classifies the whole roof's pitch
  pattern:
  1. Discards parts with gradient below `FLAT_GRADIENT_THRESHOLD` (no
     reliable direction); of the sloped remainder, only parts with
     gradient ≥ `MIN_DIRECTION_GRADIENT` are trusted directionally.
  2. Builds a footprint-area-weighted circular histogram of the surviving
     parts' downslope bearings (`HISTOGRAM_BINS` bins of 10° each,
     circularly wrapped) and finds peaks via `scipy.signal.find_peaks` on
     the histogram tiled 3× (to allow wrap-around detection), with peak
     `distance = max(1, HISTOGRAM_BINS // 8)`.
  3. Keeps only peaks whose supporting area is at least
     `MIN_PEAK_AREA_FRACTION` of the total sloped area.
  4. Classifies by surviving peak count/spacing:
     - **flat** — no sloped area, or sloped-area fraction below
       `MIN_PEAK_AREA_FRACTION`, or zero surviving peaks.
     - **single_pitch** — exactly 1 peak.
     - **gable** — exactly 2 peaks within `OPPOSITE_TOLERANCE_DEG` of 180°
       apart; otherwise **complex**.
     - **hip** — ≥ 4 peaks whose max angular gap between consecutive
       sorted peaks is ≤ `MAX_GAP_DEG`; otherwise **complex**.
     - 3 peaks → always **complex**.

Defaults (`defaults.RoofGradient`): `EDGE_BUFFER = 1.0` m,
`FLAT_GRADIENT_THRESHOLD = 0.15`, `MIN_DIRECTION_GRADIENT = 0.15`,
`MIN_PEAK_AREA_FRACTION = 0.15`, `OPPOSITE_TOLERANCE_DEG = 25.0`,
`MAX_GAP_DEG = 130.0`, `HISTOGRAM_BINS = 36`.

## Surroundings gradient (`surroundings`)

Both functions fit a single least-squares plane (with one robust
outlier-removal pass, dropping residuals beyond `OUTLIER_SIGMA` standard
deviations) through nearby DSM elevation samples, and report
`(gradient, direction)` — `direction` being the compass bearing of
steepest **ascent**. Both exclude the building's own footprint from
sampling, since wall/roof pixels would bias the fit.

- **`from_streets`** — finds OSM streets within `SEARCH_RADIUS` of the
  footprint, samples the DSM in a `STREET_BUFFER`-wide strip around them
  (footprints excluded via `BUILDING_BUFFER`), and fits the plane: "what
  is the slope of the street(s) this building fronts onto." Rows with no
  nearby street are `NaN`.
- **`from_local_terrain`** — samples the DSM in a ring directly around the
  footprint (outward `RING_BUFFER`, with the footprint plus an inner
  `EXCLUDE_BUFFER` margin removed, other footprints subtracted); needs no
  external vector data — "what is the slope of the ground immediately
  surrounding this building."

Defaults (`defaults.Surroundings`, plus `defaults.Exclusion`):
`RING_BUFFER = 10.0` m, `EXCLUDE_BUFFER = 2.0` m, `SEARCH_RADIUS = 30.0` m,
`STREET_BUFFER = 5.0` m, `OUTLIER_SIGMA = 2.0`, `NETWORK_TYPE = "drive"`,
`Exclusion.BUILDING_BUFFER = 10.0` m.

## Slenderness

```
slenderness = building_height / a
```

where `a` is the horizontal characteristic length of the footprint, taken
as the **longer side of its minimum-area rotated bounding box** — a
standard proxy for dynamic/seismic sensitivity, since slender buildings
have longer fundamental periods and are more prone to overturning/P-delta
effects. The bounding box itself is computed by the external
`footprint_attributes.direction.bbox` package, which returns side lengths
`L1` (longer) and `L2` (shorter); `a = max(L1, L2)`. Returns `NaN` where
`a <= 0`.

`footprint_attributes` cannot take `MultiPolygon` geometries, so footprints
must be exploded to single `Polygon`s first (see the example).
