# Changelog

## Unreleased

- Example notebook rewritten: numbered, compact explanations and 8 plots (source availability, source comparison, floor-height evidence, winning source, distributions, DTM terrain) plus a topic map with DTM and height rasters.

- Height priority now includes `overture_n_floors` and `osm_n_floors` (next to their height columns). An n_floors source ranked above the best height source is converted with `n_floors * floor_height` per building. Floor-height median uses only cadaster/survey n_floors paired with photo/cadaster/vantor/survey heights (never GBA, Microsoft, Overture, OSM). `n_floors` priority: cadaster, survey, overture, osm, else height / floor_height. Fixed Microsoft height matching (`microsoft_height` column).
- New `building_height.consolidate`: `normalize_height_columns`, `complete_heights` (GBA + Microsoft), `consolidate_heights` (`height`, `height_source`, `n_floors`, `n_floors_source`, floor-height median rule) and `PRIORITY`.
- `remote.pipeline.run` keeps extra columns (e.g. `photo_height`) of user-supplied footprints.

- `remote.get_footprints` / `remote.pipeline.run(aoi=...)`: footprints are downloaded automatically with `footprint_downloaders` when not provided.
- New example notebook `examples/san_francisco_panama.ipynb` (Colab-ready, 3D map via `fancymaps`).
- Added `footprint-downloaders` dependency and `fancymaps` in the `visualization` extra; LICENSE added.
- Licence changed to EUPL-1.2 (same as footprint_attributes); documentation moved from MkDocs to Sphinx (furo).
