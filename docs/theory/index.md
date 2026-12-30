# How it works

Each section below covers one computation offered by the package: the
algorithm, the formulas/thresholds involved, and the default parameters
(all defined in `building_height.defaults`, overridable per call).

Every gradient, buffer and sampling distance is computed in a **projected
(UTM) CRS**, since the DSM may be supplied in a geographic CRS (e.g.
EPSG:4326) where metric operations aren't valid. "Direction" is always a
**compass bearing**: degrees clockwise from north, computed in that
projected CRS.

## Digital Terrain Model (DTM)

Methods 1–3 and 5–10 find the ground in the DSM itself. Method 4 takes it
from a global DTM. All return a north-up array on the
working grid (area of interest at `resolution`, UTM).

| # | Function | Ground comes from |
|---|---|---|
| 1 | `dtm.from_streets` | DSM along OSM streets, away from footprints |
| 2 | `dtm.from_statistics` | 5th percentile of the DSM in a 60 m window around each pixel |
| 3 | `dtm.from_buildings` | 5th percentile of a ring around each footprint |
| 4 | `dtm.from_global` | Global bare-earth DTM (FABDEM), vertically aligned to the DSM |
| 5 | `dtm.from_pmf` | Pixels left by openings of growing size |
| 6 | `dtm.from_smrf` | The same, with a tolerance that follows the slope |
| 7 | `dtm.from_cloth` | Pixels touched by a cloth under the DSM |
| 8 | `dtm.from_progressive_tin` | Triangles that grow from the lowest points |
| 9 | `dtm.from_watershed` | Low part of every segment of the DSM |
| 10 | `dtm.from_bulldozer` | Multi-scale cloth of CNES |

`pipeline.drone_heights` runs any subset of them (1 to 4 by default) and computes heights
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
4. NaN-safe Gaussian smoothing (`SMOOTHING_SIGMA`, 10 m).

Defaults (`defaults.DTM`): `RESOLUTION = (1, 1)` m, `MAX_GRADIENT = 2.0`,
`NEIGHBOR_SEARCH_FACTOR = 6`, `MAX_DEPRESSION_DEPTH = 2.0` m,
`SMOOTHING_SIGMA = 10` m.

### Method 1: `dtm.from_streets`

1. Read the OSM street lines with `pygeofeatures.osm`, from the `pbf` file
   (`.osm.pbf`) when given, else from a source it chooses.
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

Defaults (`defaults.DTMStatistics`): `WINDOW_SIZE = 60` m,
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

1. Read a crop of a global DEM (`pygeofeatures.terrain.load`): FABDEM
   (default, bare earth), GEM-15 (bare earth), GEDTM30 (bare earth) or
   Copernicus GLO-30 (surface model). GEM-15 has 15 m pixels, the others
   about 30 m. All in EGM2008.
2. Resample onto the working grid (cubic).
3. Vertical offset = mode of `DSM − global` away from footprints (drone
   DSMs are rarely in EGM2008). `DTM = global + offset`.

Only the large-scale terrain is captured. Expect 1–3 m local error.

Defaults (`defaults.DTMGlobal`): `SOURCE = "fabdem"`,
`VERTICAL_OFFSET = "auto"`, `OFFSET_BUILDING_BUFFER = 3` m.

### Ground filters (methods 5 to 10)

Each filter decides which pixels are ground. The steps around it are shared.

1. Leave out footprints buffered by `BUILDING_BUFFER` (1 m), when given, and pits.
2. Fill what was left out by linear interpolation, so the filter sees no gap.
3. Run the filter.
4. Interpolate linearly between the ground pixels and smooth with a Gaussian of 3 m.
   Pixels more than 100 m from any data stay empty.

#### Method 5: `dtm.from_pmf`

Progressive morphological filter (Zhang et al., 2003). An opening with a
window wider than an object removes it. The window $w_k$ grows up to
`MAX_WINDOW` (60 m). A pixel is not ground when one opening lowers it by more than

$$
\mathrm{d}h_k = \min\left(s\,(w_k - w_{k-1}) + \mathrm{d}h_0,\ \mathrm{d}h_{max}\right)
$$

with the terrain slope $s$ (`SLOPE`, 0.15), $\mathrm{d}h_0$ = 0.3 m and $\mathrm{d}h_{max}$ = 1.5 m.

#### Method 6: `dtm.from_smrf`

Simple morphological filter (Pingel et al., 2013). The same openings, with a
threshold of slope times window (`SMRF_SLOPE`, 0.1), give a provisional
ground surface. A pixel is ground when it is within
`ELEVATION_THRESHOLD + ELEVATION_SCALAR × slope` of it (0.5 m and 1.25).

#### Method 7: `dtm.from_cloth`

After the cloth simulation filter (Zhang et al., 2016). A cloth is pressed
against the DSM from below. It touches the ground and cannot follow the rise
to a roof. The original simulates the fall in time. Here the cloth is
computed at rest, from a coarse grid to a fine one of `CLOTH_RESOLUTION`
(2 m). Its stiffness is given as the depth it sinks (`MAX_SAG`, 4 m) into an object
of `OBJECT_SIZE` (60 m). Pixels within `CLASS_THRESHOLD` (0.5 m) of the cloth are ground.

#### Method 8: `dtm.from_progressive_tin`

Progressive TIN densification (Axelsson, 2000). The lowest point of every
`SEED_SPACING` cell (40 m) starts a triangulation. A point joins it when its
distance to the plane of its triangle is under `MAX_DISTANCE` (1 m) and the
angles to the three corners are under `MAX_ANGLE` (12°). This repeats until few points are added.

#### Method 9: `dtm.from_watershed`

Watershed filter (Krauß, 2025). Pixels that climb to the same top form a
segment. The heights below the first minimum of its histogram are ground.
Ground areas under `MIN_GROUND_SIZE` (200 m) are kept only when they are as
low as the large ones around them. Ground then grows over slopes under `GROWTH_SLOPE` (0.1).

#### Method 10: `dtm.from_bulldozer`

Runs [Bulldozer](https://github.com/CNES/bulldozer) of CNES (Lallement et al.,
2023), a multi-scale cloth. Needs the `bulldozer` extra. `MAX_OBJECT_SIZE` is 16 m.

### Surfaces with large pixels

With 15 or 30 m pixels a filter sees few ground pixels between the buildings.
The ground model published with the surface is the first choice there. `comparison.compare` tries them all.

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
Passing `min_height=None` disables this and returns the raw values, so
negative results stay visible as a QA signal.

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

## Validation

`validation.compare_heights` scores height columns against a floor survey
and/or a reference height (e.g. GBA). Surveys contain miscounted floors and
mismatched footprints, so the metrics do not depend on scale: Spearman
correlation, implied floor height (median `height / floors`), share within
±1 floor after dividing by that floor height, and median absolute
difference to the reference.

`validation.height_errors` gives the errors in metres against a reference
height (bias, mean absolute error, root mean square error, share within a
tolerance) and the Spearman correlation.

## Heights from public data (`remote`)

`building_height.remote` estimates heights when there is no local DSM. It
needs the `remote` extra and runs from Python or the `building-height-remote`
command.

### Sources

| Column | Source | How it is read |
|---|---|---|
| `height_gem15` | GEM-15 v1.1 (Google) | `pygeofeatures.terrain.worldwide.gem15` reads the 15 m surface and ground models. Their difference is shared among the buildings of each pixel, see below. |
| `height_gba` | GlobalBuildingAtlas LoD1 (TUM) | `pygeofeatures.buildings.source_heights` reads the GBA buildings of the area. A building gives its height to a footprint when it covers at least half of it. |
| `height_ghsl` | GHS-BUILT-H R2023A, ANBH layer (JRC) | `pygeofeatures.buildings.worldwide.ghsl_height` reads the cells of the area. The 3 arc-second cell under each footprint is read. ANBH is the average net building height, taken over the built-up part of the cell only. |
| `height_public_dsm` | Copernicus DEM GLO-30 | `pygeofeatures.terrain.copernicus_dem` reads the 30 m DSM of the area. It is passed to `dtm.from_statistics` (default, or `dtm.from_buildings`) and `height.building_height`, the same code used for a local DSM. |

### Heights from a 15 m surface model

A pixel of 15 m usually holds several buildings and part of a street. Its height above ground is close to the sum of the heights of its buildings, each times the share of the pixel it covers,

$$
z_p = \mathrm{DSM}_p - \mathrm{DTM}_p \approx \sum_i a_{pi}\, h_i .
$$

$a_{pi}$ is the exact area of building $i$ inside pixel $p$ divided by the area of the pixel. The plain mean of the pixels of a building, $m_i$, is too low, because it includes street. `pygeofeatures.buildings.unmix.unmix_heights` solves all the buildings together,

$$
\min_h \sum_p \Big(z_p - \sum_i a_{pi} h_i\Big)^2 + \lambda^2 \sum_i (h_i - m_i)^2 ,
$$

with $\lambda = 0.5$ (`PRIOR_WEIGHT`). The second term holds small buildings that the pixels cannot separate. Results change little between 0.35 and 1.

### GEM-15 or GlobalBuildingAtlas

pyGeoFeatures ranks GEM-15 above GlobalBuildingAtlas, and GlobalBuildingAtlas fills the buildings without a GEM-15 height. The table has the mean absolute error of both on the same buildings, in areas of about 1.4 km with public heights.

| Area | Reference | Buildings | GEM-15 | GlobalBuildingAtlas |
|---|---|---|---|---|
| San Francisco, centre | LiDAR | 2433 | 3.3 m | 6.5 m |
| New York, Queens | roof height of the city | 2040 | 2.3 m | 3.7 m |
| New York, Midtown | roof height of the city | 938 | 24.9 m | 27.2 m |
| Rotterdam, centre | 3DBAG | 3192 | 3.1 m | 4.7 m |
| Lyon | BD TOPO | 1749 | 2.9 m | 5.2 m |
| Marseille | BD TOPO | 6169 | 3.3 m | 4.5 m |
| Pointe-à-Pitre, Guadeloupe | BD TOPO | 2582 | 2.1 m | 3.0 m |
| Saint-Denis, Réunion | BD TOPO | 1882 | 2.8 m | **2.5 m** |
| Granada | cadastre floors x 3 m | 13993 | 2.4 m | 3.3 m |
| Tallinn | ETAK | 759 | 4.8 m | 5.7 m |
| São Paulo, centre | GeoSampa | 882 | 8.1 m | 14.0 m |
| São Paulo, east | GeoSampa | 3882 | 2.0 m | 2.2 m |
| St. Gallen | swisstopo | 871 | 5.1 m | 6.3 m |
| Basel | swisstopo | 1265 | 8.6 m | **7.3 m** |

- **Tall buildings make the difference.** Above 20 m, GlobalBuildingAtlas is 11.6 m too low on average and GEM-15 3.9 m. Below 8 m both have an error of about 2.6 m. These averages leave out San Francisco, Midtown, Rotterdam and Switzerland.
- **There is no list of countries.** GlobalBuildingAtlas is better in Basel and Saint-Denis, but GEM-15 is better in other cities of the same countries.
- **A mixed rule is not better.** Taking GlobalBuildingAtlas unless GEM-15 gives more than 12 m and differs by more than 3 m has a mean error of 3.65 m over nine areas. GEM-15 alone has 3.40 m, and GlobalBuildingAtlas alone 4.90 m.
- In Fort-de-France and Cayenne, GlobalBuildingAtlas had no heights. GEM-15 has an error of 2.6 and 1.9 m there.
- Towers as in Midtown are out of reach for both.

To change the order, pass `height_priority` with `gba_height` before `gem15_height`.

In Switzerland GEM-15 is too low. The reference is the median height of the roof in the public 0.5 m models ([notebook](../examples/height_methods_switzerland.ipynb)).

| Area | Buildings | GEM-15 | GlobalBuildingAtlas | GEM-15, rank correlation | GlobalBuildingAtlas, rank correlation |
|---|---|---|---|---|---|
| Basel, centre | 1265 | 8.6 m | 7.3 m | 0.69 | 0.30 |
| St. Gallen, centre | 871 | 5.1 m | 6.3 m | 0.66 | 0.57 |

The same calculation with the Swiss surface averaged to 15 m has an error of 2.7 and 3.0 m, so most of the error comes from GEM-15 and not from the size of the pixels.

Limits.

- Check GEM-15 against some known heights before using it in a new country.
- Low buildings beside tall ones come out too high, and towers too low. Above 20 m the mean error was 4 m in San Francisco and 8 m in Rotterdam.
- Trees over or beside a building add height.
- All the buildings of the area are needed. A missing footprint passes its height to its neighbours.
- LiDAR of the United States and the Netherlands may be in the training data of GEM-15, so other countries can be less accurate.

### Source tiers and quality gates

The sources are not run as equals.

- Without error models, the fused height is that of GEM-15 where it has one. The other sources are used elsewhere.
- GBA runs first when `use_gba` is on.
- GHS-BUILT-H is sampled only for buildings that GBA did not cover. It is also skipped when GBA's covered buildings have a median height below `GHSL_MIN_MEDIAN_HEIGHT_M` (6 m), because GHS-BUILT-H overestimates low-rise areas. The gate is skipped when fewer than `GHSL_GATE_MIN_GBA_BUILDINGS` (20) buildings are covered by GBA.
- A source that returns a value for less than `MIN_YIELD_FRACTION` (10 %) of the footprints is switched off for the run (`quality.assess_source_yield`).
- Copernicus is read only where GEM-15 has no value. Its heights outside 1 to 60 m (`MIN_PLAUSIBLE_HEIGHT_M`, `MAX_PLAUSIBLE_HEIGHT_M`) are dropped, because the ground percentile can misread steep terrain. The source is also skipped when the terrain relief of the area exceeds `MAX_TRUSTED_TERRAIN_RELIEF_M` (25 m).

These gates are heuristics checked on a few areas. They are not validated across many cities.

### Error model

`calibration.error_model.fit_error_model` compares a source with a reference height (`height_reference`, from `building_height` on a local DSM) in one reference city. For each source it computes

$$
b = \operatorname{mean}(\hat h - h_{\mathrm{ref}}), \qquad
v = \operatorname{Var}(\hat h - h_{\mathrm{ref}}) .
$$

A source needs at least `MIN_BUILDINGS_TO_FIT` (20) overlapping buildings in a city.

`pool_across_reference_cities` combines the per-city fits. The standard error of each city bias is $s_i = \sqrt{v_i / n_i}$ and the weights are $w_i = 1/s_i^2$. The pooled bias is $\bar b = \sum w_i b_i / \sum w_i$. Cochran's heterogeneity statistic is

$$
Q = \sum_i w_i (b_i - \bar b)^2 ,
$$

compared with a chi-square distribution with $k-1$ degrees of freedom for $k$ cities. The bias is applied only when $p \ge 0.10$ (`HETEROGENEITY_P_THRESHOLD`) and at least two cities were used. With one city the bias is set to 0 and the variance is kept. The result is labelled in `confidence` as `multi_city_validated`, `single_reference_city`, `bias_rejected_inconsistent` or `uncalibrated_fallback`. A source with no calibration gets a standard error of `UNCALIBRATED_FALLBACK_STDERR_M` (5 m). The model is one bias and one variance per city. It has no dependence on footprint area or slope.

### Fusion

For one building, the bias corrected estimates $x_i = \hat h_i - b_i$ with variances $v_i$ are combined by inverse variance weighting:

$$
\hat x = \frac{\sum_i x_i / v_i}{\sum_i 1 / v_i}, \qquad
\operatorname{Var}(\hat x) = \frac{1}{\sum_i 1 / v_i} .
$$

With two or more sources the code tests agreement with Cochran's $Q = \sum_i w_i (x_i - \hat x)^2$ and $w_i = 1/v_i$, with $n-1$ degrees of freedom. If $p < 0.10$ the sources disagree. Then a DerSimonian and Laird between-source variance, $\tau^2 = \max\!\big(0,\,(Q-(k-1)) / (\sum w_i - \sum w_i^2/\sum w_i)\big)$, is added to every $v_i$ and the estimate is recomputed. The 90 % interval is $\hat x \pm 1.645\,\mathrm{se}$. The reported `calibration_confidence` is the weakest label among the sources used. The test assumes the sources have independent errors. The code does not check that.
