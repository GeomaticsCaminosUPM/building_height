# Changelog

## Unreleased

- BREAKING (naming convention): words are camelCase, an underscore only separates a prefix. Result columns: `nFloors`, `heightSource`, `heightColumn`, `nFloorsSource`, `nFloorsColumn` (were `n_floors`, `height_source`, ...). Source columns `<source>_nFloors` (were `<source>_n_floors`, any `<prefix>_n_floors` is renamed with a warning).
- Overture and OSM floor counts and heights are trusted for the floor-height median: `good_n_floors` defaults to cadaster, survey, Overture, OSM counts and `good_heights` to photo, cadaster, vantor, survey, Overture, OSM heights (never GBA / Microsoft). A count and a height of the same building may come from different sources.
- Priority comes only from the lists: a `*_height` / `*_nFloors` column in neither list (your own `lidar_height`) is appended last, ranked as `user_survey` (or `source_names=`), with one warning. New `append_unlisted`.
- Docs page renamed "Naming and priorities": only the columns of this package, with the default priority tables. The project-wide convention lives in exposure_database. Example notebook: Colab-aware install cell, imports and configuration in separate cells.
- New docs page **Naming conventions** (`docs/naming.rst`, top-level in the sidebar) and a `## Naming conventions` cell in the example notebook: source prefixes (`survey_`, `cadaster_`, `photo_`, `vantor_`, `overture_`, `osm_`, `gba_`, `microsoft_`), quantities (`_height`, `_n_floors`, `_year`), result columns, priority lists and ids.

- `consolidate_heights` / `complete_heights` take `height_priority` and `n_floors_priority` (and `good_heights`, `good_n_floors` for the floor-height statistics): a column in `n_floors_priority` is a floor count (multiplied by the floor height when it ranks in `height_priority`), the others are heights in metres. `priority` stays as an alias. The column naming convention (`survey_`, `cadaster_`, `photo_`, `vantor_`, ...) is documented.

- Example notebook: the first code cell after the install defines `OUTPUT = Path("output")` and every file the notebook writes (cache, `heights.gpkg`, `heights_map.html`, height rasters) goes below it, so a new project only needs that one name changed. No hard-coded output paths or city names in file names.
- Example notebook rewritten: numbered, compact explanations and 8 plots (source availability, source comparison, floor-height evidence, winning source, distributions, DTM terrain) plus a topic map with DTM and height rasters.

- Height priority now includes `overture_n_floors` and `osm_n_floors` (next to their height columns). An n_floors source ranked above the best height source is converted with `n_floors * floor_height` per building. Floor-height median uses only cadaster/survey n_floors paired with photo/cadaster/vantor/survey heights (never GBA, Microsoft, Overture, OSM). `n_floors` priority: cadaster, survey, overture, osm, else height / floor_height. Fixed Microsoft height matching (`microsoft_height` column).
- BREAKING: `height_source` / `n_floors_source` now hold the source name (`photo`, `cadaster`, `vantor`, `user_survey`, `overture`, `osm`, `gba`, `microsoft`, `height` for derived counts, unknown prefixes are `user_survey`, override with `source_names=`). The column names moved to the new `height_column` / `n_floors_column`. New `source_of`, `SOURCE_NAMES`.
- New `building_height.consolidate`: `normalize_height_columns`, `complete_heights` (GBA + Microsoft), `consolidate_heights` (`height`, `height_source`, `n_floors`, `n_floors_source`, floor-height median rule) and `PRIORITY`.
- `remote.pipeline.run` keeps extra columns (e.g. `photo_height`) of user-supplied footprints.

- `remote.get_footprints` / `remote.pipeline.run(aoi=...)`: footprints are downloaded automatically with `footprint_downloaders` when not provided.
- New example notebook `examples/san_francisco_panama.ipynb` (Colab-ready, 3D map via `fancymaps`).
- Added `footprint-downloaders` dependency and `fancymaps` in the `visualization` extra. LICENSE added.
- Licence changed to EUPL-1.2 (same as footprint_attributes). Documentation moved from MkDocs to Sphinx (furo).
