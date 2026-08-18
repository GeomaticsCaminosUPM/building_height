# building_height

DSM-based building height, roof segmentation and roof-pitch analysis.

**Author:** Miguel Ureña Pliego

## Overview

Given a Digital Surface Model (DSM) and building footprint polygons,
`building_height` derives a Digital Terrain Model (DTM), robust per-building
heights, structural roof segmentation, roof-pitch classification, ground
slope around each building, and building slenderness:

```
DSM ──┬──> dtm.from_streets / dtm.from_statistics / dtm.from_buildings ──> DTM
      │                                                 │
      └────────────────────┬────────────────────────────┘
                            v
                  height.building_height  ──> building_height, roof_elevation, ground_elevation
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

## Install

This project is set up to be used with [uv](https://docs.astral.sh/uv/):

```bash
uv sync                        # creates .venv and installs the package + dependencies
uv sync --extra dev             # also installs pytest
uv sync --extra visualization   # also installs folium/branca/ipykernel (for building_height.visualization + examples)
uv sync --extra docs            # also installs mkdocs + the material theme, to build the docs site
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
| `building_height.dtm` | Terrain extraction from the DSM: `from_streets`, `from_statistics`, `from_buildings` (requires footprints; estimates each building's ground elevation from its own footprint ring). |
| `building_height.height` | Robust building height per footprint. |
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
[`examples/data/example_remote_config.yaml`](examples/data/example_remote_config.yaml)
for an annotated, illustrative config (point its placeholder paths at your own
footprints and a reference city with a real DSM). Not imported by the core
package, so a city with a real DSM never depends on it.

## Docs

The full documentation (methodology, example walkthrough, and an
auto-generated API reference for every module) is a [MkDocs](https://www.mkdocs.org/)
site (Material theme + [mkdocstrings](https://mkdocstrings.github.io/)),
built from the Markdown sources under [`docs/`](docs/):

```bash
uv sync --extra docs
uv run mkdocs serve   # live-reloading local preview at http://127.0.0.1:8000
uv run mkdocs build   # static site output to site/
```

## Example

[`examples/santo_domingo.py`](examples/santo_domingo.py) /
[`examples/santo_domingo.ipynb`](examples/santo_domingo.ipynb) download the
real OSM street network for the area (sample data in `examples/data/`) and
compare building height computed against all three DTM methods
(`from_streets`, `from_statistics`, `from_buildings`), rendering the
comparison — plus each method's DTM ground seed points — with
`building_height.visualization.height_comparison_map`. See
[`docs/example.md`](docs/example.md) for details.

```bash
uv sync --extra visualization
uv run python examples/santo_domingo.py
# or open examples/santo_domingo.ipynb in Jupyter
```

## Tests

```bash
uv sync --extra dev
uv run pytest tests/ -v
```

The suite runs entirely on small synthetic DSM rasters/footprints generated
in-memory (no network access, no dependency on `examples/data/`), one test
file per package module.
