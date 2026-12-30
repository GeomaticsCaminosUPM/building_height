---
title: building_height
headline: "Building heights from surface models"
lead: "Ground models, heights, roof shape and slenderness from a DSM and footprints. Public data where there is no DSM."
start: getting-started/installation/
examples: examples/san_francisco_panama/
art: "Buildings of different heights"
---

building_height derives these values from a Digital Surface Model (DSM) and building footprints.
It is developed by the [Advanced Geomatics group (AGA)](https://blogs.upm.es/aga/en/) at the Universidad Politécnica de Madrid.

- a Digital Terrain Model (DTM) with ten methods
- a height per footprint
- roof parts and roof pitch classes
- ground slope and bearing around each building
- building slenderness

## Pipeline

```text
DSM ──┬──> dtm.from_streets / from_statistics / from_buildings / from_global / from_cloth ... ──> DTM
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

Directions are compass bearings (degrees clockwise from north), computed in a projected (UTM) CRS.

| Start | |
|---|---|
| [Installation](getting-started/installation.md) | install |
| [Quickstart](getting-started/quickstart.md) | first heights |
| [Ground models](guide/dtm.md) | DTM methods and global DEMs |
| [Heights from a DSM](guide/heights.md) | one call for DTMs and heights |
| [Roofs](guide/roofs.md) | parts and pitch |
| [Surroundings and slenderness](guide/surroundings.md) | slope around a building |
| [Heights from public data](guide/remote.md) | no local DSM |
| [Final height of each building](guide/consolidate.md) | one height and floor count by priority |
| [Validation and maps](guide/validation.md) | compare results |
| [How it works](theory/index.md) | formulas and defaults |
