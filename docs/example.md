# Example: Santo Domingo

Source: `examples/santo_domingo.py` (script) and
`examples/santo_domingo.ipynb` (notebook, same steps split into cells with
explanations) in the repository root.

This example compares all three DTM methods (see
[Methodology](methodology.md#digital-terrain-model-dtm)) and the resulting
building heights, on real data for Santo Domingo: the bundled DSM and
building footprints under `examples/data/`, plus the real OSM street
network for the area (downloaded automatically).

Run it with the `visualization` extra (installs `folium`/`branca`/`ipykernel`):

```bash
uv sync --extra visualization
uv run python examples/santo_domingo.py
# or, for the notebook:
uv run jupyter notebook examples/santo_domingo.ipynb
```

## What it does

1. **Pick a DSM.** `examples/data/` holds `dsm.tif` (full resolution,
   large — gitignored, not committed) plus two lighter pre-downsampled
   fallbacks, `dsm_medium_res.tif` and `dsm_low_res.tif`. The script uses
   whichever highest-resolution one is actually present.

2. **Load footprints** from `examples/data/sd_footprints.gpkg`, explode any
   `MultiPolygon` into single `Polygon`s (required both for correct
   per-building processing and because `footprint_attributes`, used by
   `slenderness`, can't take multi-part geometries), and reproject to the
   footprints' own UTM CRS so every metric buffer/distance below is in
   real metres.

3. **Resolve nodata once** via `resolve_nodata(dsm_path)` and reuse that
   same value everywhere a DTM is written or read back — otherwise a DTM
   written with one nodata value but read back assuming another produces
   wildly wrong heights (a real bug caught during development: heights
   around 32,000 m from a metadata/data nodata mismatch).

4. **Compute a DTM with each method**, all with `return_points=True` so
   the underlying ground seed points are kept for the map's point-overlay
   layers:
   - `dtm.from_streets` — Method A, samples along the OSM street network.
   - `dtm.from_statistics` — Method B, 200×200 m sliding-window ground
     percentile.
   - `dtm.from_buildings` — Method C, per-building footprint-ring
     percentile.

   Each DTM is saved to its own GeoTIFF under
   `examples/output/santo_domingo/` (`dtm_streets.tif`,
   `dtm_statistics.tif`, `dtm_buildings.tif`).

5. **Compute building height against each DTM** with
   `height.building_height(..., min_height=None)`. `min_height=None` is
   deliberate here: this map is a method-comparison/QA tool, so raw
   (possibly negative/implausible) values are kept rather than nulled —
   see [Negative heights](methodology.md#negative-heights). In normal use
   you'd leave `min_height` at its default (`0.0`) so physically
   impossible results are automatically set to `NaN`.

6. **Assemble a comparison GeoDataFrame** with one height column per
   method (`height_from_streets`, `height_from_statistics`,
   `height_from_buildings`) and save it to
   `examples/output/santo_domingo/santo_domingo_height_comparison.gpkg`.

7. **Render the interactive map** with
   `building_height.visualization.height_comparison_map`, saved to
   `examples/output/santo_domingo/santo_domingo_height_comparison_map.html`.

## Reading the map

The map has one set of **mutually-exclusive layers** (only one visible at
a time, switched via the radio-button layer control):

- One choropleth per method's building height (`Streets DTM`,
  `Statistics DTM`, `Buildings DTM`), each with its own legend.
- One choropleth per **pairwise difference** between methods
  (`Streets - Statistics`, `Streets - Buildings`, `Statistics -
  Buildings`), each on a symmetric, zero-centered diverging colormap so
  positive/negative differences read consistently regardless of magnitude.

Hovering any building shows a tooltip with every method's height value —
**a negative height (physically impossible) is rendered in red** in the
tooltip rather than being hidden, so it reads as suspect at a glance
without losing the data point.

Independently of the above, each method's **DTM ground seed points** (if
passed) are shown as a separate, independently-toggleable marker layer —
blue circles for Method A, orange squares for Method B, green triangles
for Method C — so each method's point coverage and density can be
inspected directly against the height layers.

## Output files

All outputs go to `examples/output/santo_domingo/` (gitignored — this
directory, and `examples/data/dsm.tif`, are excluded from version control
as build artifacts / large binary data):

| File | Contents |
|---|---|
| `dtm_streets.tif` | DTM from Method A |
| `dtm_statistics.tif` | DTM from Method B |
| `dtm_buildings.tif` | DTM from Method C |
| `santo_domingo_height_comparison.gpkg` | Per-building heights from all 3 methods |
| `santo_domingo_height_comparison_map.html` | Interactive comparison map |
