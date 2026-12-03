# building_height

[![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/GeomaticsCaminosUPM/building_height/blob/main/examples/san_francisco_panama.ipynb) [![Docs](https://img.shields.io/badge/docs-GitHub%20Pages-blue)](https://geomaticscaminosupm.github.io/building_height/)

DSM-based building height, roof segmentation and roof-pitch analysis.

**Author:** Miguel Ureña Pliego

## Overview

Given a Digital Surface Model (DSM) and building footprint polygons,
`building_height` derives a Digital Terrain Model (DTM), robust per-building
heights, structural roof segmentation, roof-pitch classification, ground
slope around each building, and building slenderness:

```
DSM ──┬──> dtm.from_streets / from_statistics / from_buildings / from_global ──> DTM
      │                                                 │
      └────────────────────┬────────────────────────────┘
                            v
                  height.height_statistics / building_height ──> height, roof_elevation, ground_elevation
                  (pipeline.drone_heights runs every DTM method + heights in one call)
                            │
      DSM ──> roof_parts.roof_parts ──> per-part polygons, height, gradient, direction (bearing)
                            │
                  roof_gradient.median_gradient          (simple whole-footprint gradient)
                  roof_gradient.classify_roof_direction   (flat / single_pitch / gable / hip / complex)
                            │
      DSM ──> surroundings.from_streets / from_local_terrain ──> ground gradient + bearing around a building
                            │
      footprints + building_height ──> slenderness.slenderness   (uses footprint_attributes)
```

Every module has a detailed docstring explaining its methodology, and
direction values are always compass bearings (degrees clockwise from north),
computed in a projected (UTM) CRS. See the full documentation site (below)
for a write-up of every method's algorithm, formulas and default parameters,
plus the complete API reference.

## Quick start (no local data needed)

Footprints are downloaded automatically with
[footprint_downloaders](https://github.com/GeomaticsCaminosUPM/footprint_downloaders)
(Overture > OSM > Microsoft, gaps filled by the lower-ranked sources) when you
only provide an AOI:

```python
from building_height.remote.pipeline import run

gdf = run(aoi=(-79.5200, 8.9880, -79.4930, 9.0060), cache_dir="cache")  # AOI bbox, polygon or file
gdf["height_estimate"]  # fused GBA / GHS-BUILT-H / Copernicus height, with CI columns
```

Pass `footprints_path=` (file or GeoDataFrame) to use your own footprints instead.
Without calibrated `error_models` the fusion uses the uncalibrated fallback
(wider uncertainty, no bias correction).

Example: [examples/san_francisco_panama.ipynb](examples/san_francisco_panama.ipynb)
([Open in Colab](https://colab.research.google.com/github/GeomaticsCaminosUPM/building_height/blob/main/examples/san_francisco_panama.ipynb))
downloads footprints for San Francisco, Panama City, estimates heights, writes
`heights.gpkg` to the notebook's `OUTPUT` folder (default `output/`) and shows a 3D map with
[fancymaps](https://github.com/GeomaticsCaminosUPM/fancymaps).

## Naming conventions

Full page: [Naming conventions](https://geomaticscaminosupm.github.io/building_height/naming.html).

Source columns are named `<source>_<quantity>`:

| Prefix | Where the value comes from |
|---|---|
| `survey_` | your own **field survey** |
| `cadaster_` | the **cadaster** / land registry |
| `photo_` | photogrammetry: drone or aerial photos, point clouds, lidar (old name `drone_`) |
| `vantor_` | Vantor (you provide the footprints or heights) |
| `overture_`, `osm_`, `gba_`, `microsoft_` | open datasets that are downloaded |

| Suffix | Meaning |
|---|---|
| `_height` | height in metres (values below 2 m are invalid) |
| `_n_floors` | count of floors (values below 1 are invalid) |
| `_year`, `_first_construction_year`, `_last_modification_year` | years |

Examples: `survey_height`, `survey_n_floors`, `cadaster_n_floors`, `cadaster_year`, `photo_height`. Old names
are renamed with a warning (`drone_height` to `photo_height`, `catastro_*` and `cadastre_*` to `cadaster_*`);
ambiguous ones such as `height` or `num_floors` are never guessed: map them, for example
`column_map={"height": "survey_height"}`.

**Two priority lists, best source first, both configurable.** The defaults are

```
height_priority   = photo_height, cadaster_height, vantor_height, cadaster_n_floors, survey_height, survey_n_floors,
                    overture_height, overture_n_floors, osm_height, osm_n_floors, gba_height, microsoft_height
n_floors_priority = cadaster_n_floors, survey_n_floors, overture_n_floors, osm_n_floors
```

- A column listed in `n_floors_priority` **is a count of floors**. A column listed only in `height_priority` **is a
  height in metres**.
- `height` is the first valid column of `height_priority`; a floor count that ranks there is multiplied by the
  floor height. `height_source` is the source name (`photo`, `cadaster`, `vantor`, `user_survey`, `overture`, `osm`, `gba`, `microsoft`;
  an unknown column prefix is `user_survey`, or pass `source_names={"lidar": "vantor"}`) and `height_column` the column used.
- `n_floors` is the first valid count of `n_floors_priority`; if there is none it is `round(height / floor height)`
  and `n_floors_source` / `n_floors_column` are `height`.
- The floor height is 2.9 m, or the median `height / n_floors` of the buildings that have a reliable count and a
  reliable height (at least 50 of them; never GBA, Microsoft, Overture or OSM). The reliable columns are
  `good_n_floors` (default `cadaster_n_floors`, `survey_n_floors`) and `good_heights` (default `photo_height`,
  `cadaster_height`, `vantor_height`, `survey_height`).

Use your own columns or order by passing the lists:

```python
consolidate_heights(gdf, height_priority=["lidar_height", "pisos_catastro", "survey_height"],
                    n_floors_priority=["pisos_catastro"],
                    good_heights=["lidar_height", "survey_height"], good_n_floors=["pisos_catastro"])
```

**Ids.** A footprint layer you provide can have an `id` column (or name it with `id_column="refcat"`). Your ids
are kept as strings; blanks become `user/<row>` and repeated ids get a `_2`, `_3` suffix. Downloaded footprints
get `<source>/<number>`.

## Install

Install from GitHub (pip or uv):

```bash
pip install git+https://github.com/GeomaticsCaminosUPM/building_height
uv add git+https://github.com/GeomaticsCaminosUPM/building_height
```

This project is set up to be used with [uv](https://docs.astral.sh/uv/):

```bash
uv sync                        # creates .venv and installs the package + dependencies
uv sync --extra dev             # also installs pytest
uv sync --extra visualization   # also installs folium/branca/ipykernel (for building_height.visualization + examples)
uv sync --group docs            # Sphinx + furo, to build the docs site
```

Plain `pip` also works (`pip install -e .`) if you'd rather manage your own
virtual environment.

`footprint_attributes` is installed straight from GitHub as declared in
`pyproject.toml`. OSM street downloads (`dtm.from_streets`,
`surroundings.from_streets`) need internet access but go through the primary
OSM API directly (`building_height._osm`), not the Overpass API.

## Modules

| Module | Purpose |
|---|---|
| `building_height.dtm` | DTM, four methods: `from_streets` (OSM streets), `from_statistics` (200 m moving 5th percentile), `from_buildings` (ring around each footprint), `from_global` (FABDEM aligned to the DSM). |
| `building_height.height` | Building height per footprint (`height_statistics`: per-pixel `DSM - DTM` stats). |
| `building_height.pipeline` | Run the four DTM methods and heights in one call (`drone_heights`). |
| `building_height.global_dem` | Download global DEMs: FABDEM, GEDTM30, Copernicus GLO-30. |
| `building_height.preprocessing` | Warp a drone DSM to a UTM working copy (`prepare_dsm`). |
| `building_height.validation` | Compare heights with a floor survey / reference height. |
| `building_height.roof_parts` | Roof segmentation into structural parts. |
| `building_height.roof_gradient` | Per-part and whole-roof inclination/pitch classification. |
| `building_height.surroundings` | Ground slope and bearing around a building (`from_streets`, `from_local_terrain`). |
| `building_height.slenderness` | Height / horizontal-size ratio. |
| `building_height.defaults` | Every tunable parameter's default value, in one place. |
| `building_height.visualization` | Interactive folium maps (e.g. `height_comparison_map`); requires the `visualization` extra and is not imported by the core package. |
| `building_height.remote` | Estimates building height for a city with no local DSM, from public global datasets instead. Optional extra, see Remote heights below. |

## Remote heights

Everything above needs a real DSM for the city being analysed. `building_height.remote`
is for the common case where no local DSM exists: it estimates each building's height
from public global datasets instead, for research use.

It combines up to three sources per building, in order of preference: GlobalBuildingAtlas
(a global dataset with a height estimate per building), GHS-BUILT-H (a coarser global
height grid, used when GlobalBuildingAtlas has no usable value), and Copernicus GLO-30
(a global terrain model, used as a last resort). Each source's typical error is measured
against a real DSM in one or more reference cities first, so that error is reported
alongside every estimate instead of being hidden.

Install the extra and run the CLI:

```bash
uv sync --extra remote
uv run building-height-remote calibrate --config path/to/config.yaml
uv run building-height-remote run --config path/to/config.yaml
```

See [`src/building_height/remote/config.py`](src/building_height/remote/config.py) for
every config option, and
[`examples/remote_heights/config.yaml`](examples/remote_heights/config.yaml)
for an annotated, illustrative config (point its placeholder paths at your own
footprints and a reference city with a real DSM). Not imported by the core
package, so a city with a real DSM never depends on it.

## Docs

The full documentation (methodology, example walkthrough, and an
auto-generated API reference for every module) is a [Sphinx](https://www.sphinx-doc.org/)
site (furo theme), published at
<https://geomaticscaminosupm.github.io/building_height/> and built from the
sources under [`docs/`](docs/):

```bash
uv sync --group docs
uv run sphinx-build -b html docs site   # static site output to site/
```

## Examples

One folder per example under [`examples/`](examples/), each with its own data,
a notebook (rendered in the docs) and a README.

| Example | Content |
|---|---|
| [`drone_santo_domingo/`](examples/drone_santo_domingo/) | Drone DSM of Ensanche Quisqueya → a DTM with each of the four methods → per-footprint heights, compared with GBA and a field survey of floors |
| [`remote_heights/`](examples/remote_heights/) | Annotated config for the `building-height-remote` CLI |

```bash
uv sync --extra remote --extra visualization
uv run --with jupyterlab jupyter lab examples/drone_santo_domingo/drone_santo_domingo.ipynb
# or: uv run python examples/drone_santo_domingo/drone_santo_domingo.py
```

## Tests

```bash
uv sync --extra dev
uv run pytest tests/ -v
```

The suite runs entirely on small synthetic DSM rasters/footprints generated
in-memory (no network access, no dependency on `examples/`), one test
file per package module.

## License

European Union Public Licence v1.2 (EUPL-1.2). See [LICENSE](LICENSE).
