# building_height

[![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/GeomaticsCaminosUPM/building_height/blob/main/examples/san_francisco_panama.ipynb) [![Docs](https://img.shields.io/badge/docs-GitHub%20Pages-blue)](https://geomaticscaminosupm.github.io/building_height/)

DSM-based building height, roof segmentation and roof-pitch analysis.

**Author:** Miguel Ureña Pliego

## Overview

Given a Digital Surface Model (DSM) and building footprint polygons,
`building_height` derives a Digital Terrain Model (DTM), per-building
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

## Naming and priorities

Full page: [Naming and priorities](https://geomaticscaminosupm.github.io/building_height/naming.html). The
project-wide convention (camelCase words, `rs_` for remote sensing, source prefixes) is described in the
[exposure_database](https://geomaticscaminosupm.github.io/exposure_database/naming.html) documentation.

**Columns it reads.** `<source>_height` is metres (below 2 m is invalid) and `<source>_nFloors` is a count of
floors (below 1 is invalid). `<source>` is `survey`, `cadaster`, `photo` (photogrammetry, drone, lidar), `vantor`,
`overture`, `osm`, `gba` or `microsoft`. Old names are renamed with a warning (`drone_height`, `cadastre_*`,
`<prefix>_n_floors`). Ambiguous ones such as `height` are never guessed:
`column_map={"height": "survey_height"}`.

**Two priority lists, best source first, both configurable.** The defaults are

```
height_priority   = photo_height, cadaster_height, vantor_height, cadaster_nFloors, survey_height, survey_nFloors,
                    overture_height, overture_nFloors, osm_height, osm_nFloors, gba_height, microsoft_height
n_floors_priority = cadaster_nFloors, survey_nFloors, overture_nFloors, osm_nFloors
```

- A column in `n_floors_priority` **is a count of floors**. A column only in `height_priority` **is a height in
  metres**. A count that ranks in `height_priority` is multiplied by the floor height.
- `height` is the first valid column of `height_priority`. `heightSource` is the source name (`photo`, `cadaster`,
  `vantor`, `user_survey`, `overture`, `osm`, `gba`, `microsoft`) and `heightColumn` the column used.
- `nFloors` is the first valid count of `n_floors_priority`, else `round(height / floor height)`
  (`nFloorsSource` / `nFloorsColumn` are then `height`).
- **How is a column with your own prefix ranked (`lidar_height`)?** Only by the lists. A `*_height` / `*_nFloors`
  column that is in neither list is added after the listed ones, with one warning, and its source name is
  `user_survey` (or `source_names={"lidar": "lidar"}`). List it to choose its rank:
  `height_priority=["lidar_height", *PRIORITY]`.
- The floor height is 2.9 m, or the median `height / nFloors` of at least 50 buildings with a trusted count
  (`good_n_floors`: cadaster, survey, Overture, OSM) and a trusted height (`good_heights`: photo, cadaster, vantor,
  survey, Overture, OSM, never the modelled GBA / Microsoft heights). Count and height may come from different
  sources of the same building.

```python
consolidate_heights(gdf, height_priority=["lidar_height", "pisos_catastro", "survey_height"],
                    n_floors_priority=["pisos_catastro"],
                    good_heights=["lidar_height", "survey_height"], good_n_floors=["pisos_catastro"])
```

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
| `building_height.visualization` | Interactive folium maps (e.g. `height_comparison_map`), requires the `visualization` extra and is not imported by the core package. |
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
