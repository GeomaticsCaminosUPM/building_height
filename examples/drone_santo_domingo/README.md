# Drone DSM → building heights, Ensanche Quisqueya (Santo Domingo)

A DTM with each of the four `building_height.dtm` methods, per-footprint
heights, GlobalBuildingAtlas heights, and a comparison with a field survey of floors.

```bash
uv sync --extra remote --extra visualization
uv run --with jupyterlab jupyter lab examples/drone_santo_domingo/drone_santo_domingo.ipynb
# or the script (~1 min, ~1 GB RAM):
uv run python examples/drone_santo_domingo/drone_santo_domingo.py
```

| File | Content |
|---|---|
| `drone_santo_domingo.ipynb` | Notebook with figures (also in the docs) |
| `drone_santo_domingo.py` | Same pipeline as a script |
| `prepare_data.py` | Rebuilds `data/dsm.tif` from the 10 cm original |

## Data (`data/`)

| File | Content |
|---|---|
| `dsm.tif` | Drone DSM, 0.5 m, UTM 19N, 13 MB |
| `ensanche_quisqueya_footprints.gpkg` | 1464 footprints: `id`, `survey_n_floors` (822 surveyed; some miscounted or mismatched) |
| `_raw/dsm_10cm.tif` | Original drone DSM, ~10 cm, EPSG:4326, 652 MB (not in git) |
| `_cache/` | Downloads: OSM extract, FABDEM crop, GBA tile ~300 MB (not in git) |

## Output (`output/`, not in git)

| File | Content |
|---|---|
| `dtm_<method>.tif` | DTM of each method: `streets`, `statistics`, `buildings`, `global` |
| `dtm_seeds_<method>.gpkg` | Ground points of methods 1–3 |
| `ensanche_quisqueya_heights.gpkg` | `id`, `survey_n_floors`, `gba_height`, `<method>_height` (m) |
| `ensanche_quisqueya_height_statistics.gpkg` | All `DSM − DTM` statistics per method |
| `evaluation.csv` | Agreement with the survey and GBA |
| `height_comparison_map.html` | Interactive map (notebook only) |
