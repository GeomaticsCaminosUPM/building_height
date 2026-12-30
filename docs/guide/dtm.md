# Ground models

| Function | Ground comes from | Needs |
|---|---|---|
| `dtm.from_cloth` | a cloth pressed against the DSM from below | |
| `dtm.from_progressive_tin` | triangles that grow from the lowest points | |
| `dtm.from_bulldozer` | the multi-scale cloth of CNES | `bulldozer` extra |
| `dtm.from_pmf`, `dtm.from_smrf` | openings with windows of growing size | |
| `dtm.from_watershed` | the low part of every segment of the DSM | |
| `dtm.from_statistics` | low percentile of the DSM around each pixel | |
| `dtm.from_streets` | DSM along OSM streets | network |
| `dtm.from_buildings` | ring around each footprint | footprints |
| `dtm.from_global` | global DEM, aligned to the DSM | network |

## Which one

| DSM | Use |
|---|---|
| Drone, LiDAR or satellite stereo with pixels of 1 m or less | `from_cloth`, with footprints when you have them |
| 15 to 30 m | the ground published with it, or `from_statistics` |

Mean absolute error of the ground under the buildings against the surveyed ground, in metres. The DSM has pixels of 0.5 m and the footprints are given.

| Ground | Basel | St. Gallen |
|---|---|---|
| `cloth` | 0.5 | 0.4 |
| `progressive_tin` | 0.7 | 0.4 |
| `bulldozer` | 0.7 | 0.5 |
| `pmf` | 0.9 | 0.6 |
| `smrf` | 1.0 | 0.7 |
| `statistics` | 1.6 | 1.2 |
| `watershed` | 1.6 | 1.4 |
| GEM-15 ground, 15 m | 1.8 | 1.5 |
| `streets` | 2.0 | 1.5 |
| `buildings` | 2.1 | 2.2 |
| FABDEM, 30 m | 3.4 | 2.0 |
| GEDTM30, 30 m | 7.5 | 5.0 |

These are two dense areas of 1 km². The defaults were set with two others. The notebook [Ground methods and surfaces compared](../examples/height_methods_switzerland.ipynb) shows these errors and those of the heights.

Each returns a north-up array in UTM. Formulas and defaults are in [How it works](../theory/index.md#digital-terrain-model-dtm).

```python
from building_height import dtm

ground = dtm.from_cloth("work/dsm.tif", footprints=footprints.geometry)
ground = dtm.from_statistics("work/dsm.tif", footprints=footprints.geometry)
```

`pipeline.drone_heights(..., methods=("cloth", "statistics"))` runs several and gives the heights with each. The names are the functions without `from_`.

## Streets

`from_streets` reads OSM through `pygeofeatures.osm`. Give `pbf` to read your own `.osm.pbf` file.

```python
ground = dtm.from_streets("work/dsm.tif", footprints=footprints.geometry, pbf="cache/region.osm.pbf")
```

## Global DEMs

`from_global` reads them with `pygeofeatures.terrain.load`.

| `source` | Surface | Licence |
|---|---|---|
| `fabdem` (default) | bare earth | CC BY-NC-SA 4.0, **non commercial use only** |
| `gem15` | bare earth, 15 m | CC BY 4.0 |
| `gedtm30` | bare earth | CC BY 4.0 |
| `copernicus` | surface, with buildings and trees | free with attribution |

```python
ground = dtm.from_global("work/dsm.tif", footprints=footprints.geometry, source="gedtm30", cache_dir="cache/dem")
```
