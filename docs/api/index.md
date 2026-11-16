# API reference

Auto-generated from the package's own docstrings (Google style). Each page
below covers one module; see [Methodology](../methodology.md) for the
narrative write-up of the algorithms behind them.

| Module | Purpose |
|---|---|
| [`building_height.dtm`](dtm.md) | DTM, four methods: `from_streets`, `from_statistics`, `from_buildings`, `from_global`. |
| [`building_height.height`](height.md) | Building height per footprint (`height_statistics`, `building_height`). |
| [`building_height.pipeline`](pipeline.md) | Run the four DTM methods and heights in one call. |
| [`building_height.global_dem`](global_dem.md) | Download global DEMs (FABDEM, GEDTM30, Copernicus). |
| [`building_height.preprocessing`](preprocessing.md) | Warp a drone DSM to a metric working copy. |
| [`building_height.validation`](validation.md) | Compare heights with a floor survey / reference. |
| [`building_height.roof_parts`](roof_parts.md) | Roof segmentation into structural parts. |
| [`building_height.roof_gradient`](roof_gradient.md) | Per-part and whole-roof inclination/pitch classification. |
| [`building_height.surroundings`](surroundings.md) | Ground slope and bearing around a building. |
| [`building_height.slenderness`](slenderness.md) | Height / horizontal-size ratio. |
| [`building_height.defaults`](defaults.md) | Every tunable parameter's default value, in one place. |
| [`building_height.visualization`](visualization.md) | Interactive folium maps (requires the `visualization` extra). |
| [`building_height.remote`](remote.md) | Heights from public data when there is no local DSM (requires the `remote` extra). |
