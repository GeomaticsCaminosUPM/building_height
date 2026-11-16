# building_height

DSM-based building height, roof segmentation and roof-pitch analysis.

**Author:** Miguel Ureña Pliego

## What it does

Given a Digital Surface Model (DSM) and building footprint polygons,
`building_height` derives:

- a **Digital Terrain Model (DTM)** via four independent methods (OSM streets,
  moving-window percentile, footprint rings, global DTM)
- robust **building height** per footprint (roof minus ground elevation)
- **roof segmentation** into structurally distinct parts
- **roof-pitch classification** (flat / single pitch / gable / hip / complex)
- **ground slope and bearing** around each building
- **building slenderness** (height / footprint aspect ratio)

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
computed in a projected (UTM) CRS.

## Where to go next

<div class="grid cards" markdown>

- :material-function-variant:{ .lg .middle } **[Methodology](methodology.md)**

    ---

    The algorithm, formulas and default parameters behind every method.

- :material-notebook:{ .lg .middle } **[Examples](examples/index.md)**

    ---

    Four DTMs and per-building heights for Ensanche Quisqueya, checked against a floor survey.

- :material-api:{ .lg .middle } **[API reference](api/index.md)**

    ---

    Auto-generated reference for every public module, function and class.

</div>

## Install

This project is set up to be used with [uv](https://docs.astral.sh/uv/):

```bash
uv sync                        # creates .venv and installs the package + dependencies
uv sync --extra dev             # also installs pytest
uv sync --extra visualization   # also installs folium/branca/ipykernel/matplotlib (for building_height.visualization + examples)
uv sync --extra docs            # also installs mkdocs, the material theme and mkdocs-jupyter, to build this site
```

Plain `pip` also works (`pip install -e .`) if you'd rather manage your own
virtual environment.

`footprint_attributes` is installed straight from GitHub as declared in
`pyproject.toml`; OSM street downloads (`dtm.from_streets`,
`surroundings.from_streets`) need internet access but go through the primary
OSM API directly (`building_height._osm`), not the Overpass API.

## Modules

| Module | Purpose |
|---|---|
| [`building_height.dtm`](api/dtm.md) | DTM, four methods: `from_streets`, `from_statistics`, `from_buildings`, `from_global`. |
| [`building_height.height`](api/height.md) | Building height per footprint (`height_statistics`, `building_height`). |
| [`building_height.pipeline`](api/pipeline.md) | Run the four DTM methods and heights in one call. |
| [`building_height.global_dem`](api/global_dem.md) | Download global DEMs (FABDEM, GEDTM30, Copernicus GLO-30). |
| [`building_height.preprocessing`](api/preprocessing.md) | Warp a drone DSM to a metric working copy. |
| [`building_height.validation`](api/validation.md) | Compare heights with a floor survey / reference height. |
| [`building_height.roof_parts`](api/roof_parts.md) | Roof segmentation into structural parts. |
| [`building_height.roof_gradient`](api/roof_gradient.md) | Per-part and whole-roof inclination/pitch classification. |
| [`building_height.surroundings`](api/surroundings.md) | Ground slope and bearing around a building. |
| [`building_height.slenderness`](api/slenderness.md) | Height / horizontal-size ratio. |
| [`building_height.defaults`](api/defaults.md) | Every tunable parameter's default value, in one place. |
| [`building_height.visualization`](api/visualization.md) | Interactive folium maps; requires the `visualization` extra and is not imported by the core package. |
