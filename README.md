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
