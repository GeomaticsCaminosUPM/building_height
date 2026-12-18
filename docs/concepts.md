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

Four independent methods. Methods 1–3 derive the ground from the DSM itself.
Method 4 takes it from a global DTM. All return a north-up array on the
working grid (area of interest at `resolution`, UTM).

| # | Function | Ground comes from |
|---|---|---|
| 1 | `dtm.from_streets` | DSM along OSM streets, away from footprints |
| 2 | `dtm.from_statistics` | 5th percentile of the DSM in a 200 m window around each pixel |
| 3 | `dtm.from_buildings` | 5th percentile of a ring around each footprint |
| 4 | `dtm.from_global` | Global bare-earth DTM (FABDEM), vertically aligned to the DSM |

`pipeline.drone_heights` runs any subset of them and computes heights
against each (see [Building height](#building-height)).

### Excavations and pits

Closed depressions (excavations, basements, pools) sit metres below the
street and would be read as ground by methods 1–3. They are found by
filling every closed depression to its spill level and masking pixels more
than `MAX_DEPRESSION_DEPTH` (2 m) below it (`dtm._depressions`). Open
terrain drains to the raster edge and is kept.

### Shared TIN back end (methods 1 and 3)

1. Reject seeds whose gradient to their neighbours exceeds `MAX_GRADIENT`
   (checked with 50 and 10 neighbours) or with no neighbour within
   `seed_spacing × NEIGHBOR_SEARCH_FACTOR`.
2. TIN interpolation (linear Delaunay), nearest-neighbour outside the hull.
3. Drop seeds where the interpolated surface is implausibly steep and
   re-interpolate.
4. NaN-safe Gaussian smoothing (`SMOOTHING_SIGMA`, 100 m).

Defaults (`defaults.DTM`): `RESOLUTION = (1, 1)` m, `MAX_GRADIENT = 2.0`,
`NEIGHBOR_SEARCH_FACTOR = 6`, `MAX_DEPRESSION_DEPTH = 2.0` m,
`SMOOTHING_SIGMA = 100` m.

### Method 1: `dtm.from_streets`

1. Download the OSM street network (OSM API, not Overpass).
2. Sample points every `SAMPLING_DISTANCE` pixels along the streets.
3. Drop points inside a footprint. Restrict each point's window
   (`SEARCH_RADIUS`) to the street ribbon (`STREET_BUFFER`) minus footprints
   buffered by `BUILDING_BUFFER` (10 m), so nothing near a building is sampled.
4. Ground = lowest significant histogram mode of the window.
5. Shared TIN back end.

Defaults (`defaults.DTMStreets`): `SAMPLING_DISTANCE = 50` px,
`SEARCH_RADIUS = 25` m, `STREET_BUFFER = 3` m, `MIN_VALID_FRACTION = 0.1`.

### Method 2: `dtm.from_statistics`

Ground at each pixel = `PERCENTILE` of the valid DSM pixels in a
`WINDOW_SIZE` square centred on it, after excluding footprints
(`BUILDING_BUFFER`) and pits. No vector data needed.

- Exact moving percentile via binned window histograms (`BIN_WIDTH`),
  evaluated every `GRID_SPACING` and bilinearly interpolated.
- Slope bias is removed by recomputing the percentile on
  `DSM − smoothed first-pass DTM` (`DETREND_ITERATIONS`).

Defaults (`defaults.DTMStatistics`): `WINDOW_SIZE = 200` m,
`PERCENTILE = 5`, `BUILDING_BUFFER = 2` m, `GRID_SPACING = 5` m,
`BIN_WIDTH = 0.1` m, `DETREND_ITERATIONS = 1`, `SMOOTHING_SIGMA = 10` m.

### Method 3: `dtm.from_buildings`

Requires footprints.

1. Ring = footprint buffered by `OUTER_BUFFER` minus footprint buffered by
   `INNER_BUFFER`, minus every other footprint.
2. The building's ground = `PERCENTILE` of the DSM in its ring. Written into
   every pixel of its footprint.
3. Between buildings: TIN of footprint-boundary points carrying those values.

Defaults (`defaults.DTMBuildings`): `OUTER_BUFFER = 20` m,
`INNER_BUFFER = 2` m, `PERCENTILE = 5`, `BOUNDARY_POINT_SPACING = 5` m.

### Method 4: `dtm.from_global`

1. Download a crop of a global DEM (`global_dem.download`): FABDEM
   (default, bare earth), GEDTM30 (bare earth) or Copernicus GLO-30
   (surface model). All ~30 m, EGM2008. No free global bare-earth DTM is
   finer than 30 m.
2. Resample onto the working grid (cubic).
3. Vertical offset = mode of `DSM − global` away from footprints (drone
   DSMs are rarely in EGM2008). `DTM = global + offset`.

Only the large-scale terrain is captured. Expect 1–3 m local error.

Defaults (`defaults.DTMGlobal`): `SOURCE = "fabdem"`,
`VERTICAL_OFFSET = "auto"`, `OFFSET_BUILDING_BUFFER = 3` m.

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

Handles multi-level roofs, antennas, water tanks and edge pixels:

1. Erode the footprint inward by `EDGE_BUFFER` (mixed roof/wall/ground
   pixels at the edge are dropped). Footprints too small to erode use the
   full polygon.
2. Histogram of the remaining DSM values: `HISTOGRAM_BINS` equal-width bins
   between the footprint's own minimum and maximum.
3. Keep the bins holding at least `MIN_PIXEL_FRACTION` of the pixels
   (significant levels). Small structures (antennas, tanks) and small low
   patches (courtyards) fall below it.
4. Roof elevation = **median of the pixels in the highest significant bin**.

This is the main top roof level, so it is biased up relative to the median:
a rooftop structure covering ≥ `MIN_PIXEL_FRACTION` of the footprint sets
the height. Raise `min_pixel_fraction` (e.g. 0.2–0.3) to ignore larger
rooftop structures. The bin width scales with each footprint's value range,
so a tall spike widens the bins and can merge close roof levels.

If no bin reaches `MIN_PIXEL_FRACTION` (only possible when
`MIN_PIXEL_FRACTION > 1 / HISTOGRAM_BINS`), the overall median is used when
the values are compact, else `None`.

### Ground elevation

Median of DTM values in a ring around the footprint
(`footprint.buffer(GROUND_BUFFER)` minus the footprint itself), sampled
from the ring, not under the building, because the DTM has no real
measurement there (the DTM step interpolated across the excluded footprints). The ring's median approximates the
elevation at the footprint's perimeter and works on sloped terrain.

### Per-pixel statistics (`height.height_statistics`)

Used by the pipeline. Instead of `roof − ring ground`, heights are computed
pixel by pixel, so the terrain under each roof pixel is used (correct on
slopes):

1. Warp DSM (average when coarsening) and DTM (bilinear) onto a common
   `STATS_RESOLUTION` grid, in `STATS_TILE_SIZE` tiles to bound memory.
2. `nDSM = DSM − DTM`.
3. Take the nDSM pixels of each eroded footprint (as in
   [Roof elevation](#roof-elevation)).
4. `height` = the roof-elevation estimator above applied to the nDSM
   values (median of the highest significant histogram bin).

Other columns: `height_median`, `height_mean`, `height_p90`, `height_max`,
`height_std` (of the same nDSM pixels), `roof_elevation` (estimator on the
DSM), `ground_elevation` (median DTM under the footprint), `n_pixels`.
`height_median` is a more conservative alternative to `height`.

### Negative heights

A building cannot physically have negative height,
`roof_elevation < ground_elevation` always signals an unreliable upstream
read for that building, not a real result. Two common causes:

- **A bad roof read**: e.g. a small or oddly-shaped footprint where too
  few pixels survive the edge erosion for the histogram-mode logic to be
  trustworthy.
- **DTM interpolation ambiguity**: sparse ground samples straddling a real
  sharp terrain feature (riverbank, bluff, escarpment) can yield an
  implausible interpolated "ground level" for a building sited between
  them: purely from sample spacing, not sample error.

`building_height` sets any result below `min_height` (including negative
values) to `NaN` and issues a `UserWarning` with the affected count.
Passing `min_height=None` disables this and returns the raw values, used
by the drone example's comparison map so negative results stay visible
(highlighted in red) as a QA signal.

Defaults (`defaults.Height`): `EDGE_BUFFER = 1.5` m,
`GROUND_BUFFER = 3.0` m, `MIN_PIXEL_FRACTION = 0.05`,
`HISTOGRAM_BINS = 10`, `MIN_HEIGHT = 0.0`, `STATS_RESOLUTION = (0.5, 0.5)` m,
`STATS_TILE_SIZE = 1000` m.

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

1. **Gradient field**: per-pixel gradient magnitude and compass bearing.
   Nodata gaps are filled from the nearest valid pixel first.
2. **Segmentation**: classify pixels as gradient-continuous vs.
   discontinuous via a statistical MAD-based outlier test on the roof's
   own gradient-magnitude distribution: a pixel is a discontinuity if its
   gradient exceeds `median + GRADIENT_THRESHOLD_K * MAD`, floored at
   `MIN_GRADIENT_THRESHOLD` (protects near-flat roofs from
   over-segmentation by noise). Connected continuous regions become
   candidate parts, grown to cover every pixel. Parts smaller than
   `MIN_AREA_FRACTION` of the footprint's valid pixel count are merged
   into their nearest larger neighbour.
3. **Vectorize**: vectorize each surviving label
   (`rasterio.features.shapes`), regularize the polygon toward
   straight/right-angled edges, and summarize the part's median elevation,
   mean gradient magnitude, and magnitude-weighted circular mean gradient
   bearing (its downslope aspect).
4. Streams building-by-building via a generator (`iter_windows`) rather
   than materializing every building's raster window in memory at once,
   keeps peak memory flat at city scale.

Output columns: `building_id`, `geometry`, `height` (median part
elevation), `gradient` (mean gradient magnitude), `direction`
(magnitude-weighted circular mean gradient bearing).

Defaults (`defaults.RoofParts`): `EDGE_BUFFER = 1.0` m,
`GRADIENT_THRESHOLD_K = 3.0`, `MIN_GRADIENT_THRESHOLD = 0.3`,
`MIN_AREA_FRACTION = 0.03`.

## Roof gradient and pitch classification (`roof_gradient`)

- **`median_gradient`**: a simple whole-building steepness index: the
  median DSM gradient magnitude inside the (edge-eroded) footprint.
  Deliberately simple. Does not separate structural steps from genuine
  slope the way `roof_parts` does.
- **`part_statistics`**: adds each part's planar `area` to the
  `roof_parts` output table.
- **`classify_roof_direction`**: classifies the whole roof's pitch
  pattern:
  1. Discards parts with gradient below `FLAT_GRADIENT_THRESHOLD` (no
     reliable direction). Of the sloped remainder, only parts with
     gradient ≥ `MIN_DIRECTION_GRADIENT` are trusted directionally.
  2. Builds a footprint-area-weighted circular histogram of the surviving
     parts' downslope bearings (`HISTOGRAM_BINS` bins of 10° each,
     circularly wrapped) and finds peaks via `scipy.signal.find_peaks` on
     the histogram tiled 3× (to allow wrap-around detection), with peak
     `distance = max(1, HISTOGRAM_BINS // 8)`.
  3. Keeps only peaks whose supporting area is at least
     `MIN_PEAK_AREA_FRACTION` of the total sloped area.
  4. Classifies by surviving peak count/spacing:
     - **flat**: no sloped area, or sloped-area fraction below
       `MIN_PEAK_AREA_FRACTION`, or zero surviving peaks.
     - **single_pitch**: exactly 1 peak.
     - **gable**: exactly 2 peaks within `OPPOSITE_TOLERANCE_DEG` of 180°
       apart. Otherwise **complex**.
     - **hip**: ≥ 4 peaks whose max angular gap between consecutive
       sorted peaks is ≤ `MAX_GAP_DEG`. Otherwise **complex**.
     - 3 peaks → always **complex**.

Defaults (`defaults.RoofGradient`): `EDGE_BUFFER = 1.0` m,
`FLAT_GRADIENT_THRESHOLD = 0.15`, `MIN_DIRECTION_GRADIENT = 0.15`,
`MIN_PEAK_AREA_FRACTION = 0.15`, `OPPOSITE_TOLERANCE_DEG = 25.0`,
`MAX_GAP_DEG = 130.0`, `HISTOGRAM_BINS = 36`.

## Surroundings gradient (`surroundings`)

Both functions fit a single least-squares plane (with one
outlier-removal pass, dropping residuals beyond `OUTLIER_SIGMA` standard
deviations) through nearby DSM elevation samples, and report
`(gradient, direction)`: `direction` being the compass bearing of
steepest **ascent**. Both exclude the building's own footprint from
sampling, since wall/roof pixels would bias the fit.

- **`from_streets`**: finds OSM streets within `SEARCH_RADIUS` of the
  footprint, samples the DSM in a `STREET_BUFFER`-wide strip around them
  (footprints excluded via `BUILDING_BUFFER`), and fits the plane: "what
  is the slope of the street(s) this building fronts onto." Rows with no
  nearby street are `NaN`.
- **`from_local_terrain`**: samples the DSM in a ring directly around the
  footprint (outward `RING_BUFFER`, with the footprint plus an inner
  `EXCLUDE_BUFFER` margin removed, other footprints subtracted). Needs no
  external vector data: "what is the slope of the ground immediately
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
as the **longer side of its minimum-area rotated bounding box**.
It is a standard proxy for dynamic/seismic sensitivity, since slender buildings
have longer fundamental periods and are more prone to overturning/P-delta
effects. The bounding box itself is computed by the external
`footprint_attributes.direction.bbox` package, which returns side lengths
`L1` (longer) and `L2` (shorter). `a = max(L1, L2)`. Returns `NaN` where
`a <= 0`.

`footprint_attributes` cannot take `MultiPolygon` geometries, so footprints
must be exploded to single `Polygon`s first (`gdf.explode(index_parts=False)`).

## Consolidating heights and floors

`consolidate.consolidate_heights` builds the final `height` and `nFloors` from
ranked source columns (best first): `photo_height`, `cadaster_height`,
`vantor_height`, `cadaster_nFloors`, `survey_height`, `survey_nFloors`,
`overture_height`, `overture_nFloors`, `osm_height`, `osm_nFloors`,
`gba_height`, `microsoft_height`. Per building, `height` is the best valid value
(below 2 m is invalid). If a floor-count column outranks the best height column,
the height is `nFloors * floor_height`. `heightSource` is the source name (e.g. `cadaster`) and `heightColumn` the column.
`nFloors` is the first of `cadaster_nFloors`, `survey_nFloors`,
`overture_nFloors`, `osm_nFloors`, else `round(height / floor_height)`.

`floor_height` defaults to 2.9 m. With at least 50 buildings that have a real
trusted floor count (cadaster, survey, Overture, OSM) and a trusted height
(photo, cadaster, vantor, survey, Overture, OSM) it becomes their median
`height / nFloors`. The modelled GBA and Microsoft heights are never used for
this statistic. Columns with your own prefix (`lidar_height`) are ranked only
if you list them in `height_priority`. Otherwise they are added last, with a
warning, as `user_survey`.

## Validation

`validation.compare_heights` scores height columns against a floor survey
and/or a reference height (e.g. GBA). Surveys contain miscounted floors and
mismatched footprints, so the metrics do not depend on scale: Spearman
correlation, implied floor height (median `height / floors`), share within
±1 floor after dividing by that floor height, and median absolute
difference to the reference.

## Naming conventions

Column names, prefixes (`survey_`, `cadaster_`, ...), priority lists and ids are described on the [Naming conventions](naming.rst) page.
