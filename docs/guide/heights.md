# Heights from a DSM

## All methods in one call

```python
from building_height import pipeline

result = pipeline.drone_heights("work/dsm.tif", footprints, output_dir="work",
                                methods=("statistics", "buildings"))
```

| Result | Content |
|---|---|
| `heights` | footprints with `<method>_height` in metres |
| `statistics` | `<method>_<statistic>` columns of `height_statistics` |
| `dtm_paths` | `dtm_<method>.tif` |
| `seed_paths` | ground points of each method |
| `info` | runtime, vertical offset of the global DTM |

`methods` accepts `streets`, `statistics`, `buildings` and `global`. `method_kwargs` passes arguments to one method.

```python
pipeline.drone_heights("work/dsm.tif", footprints, "work",
                       method_kwargs={"streets": {"pbf": "cache/region.osm.pbf"}})
```

## With your own DTM

```python
from building_height import height

buildings = height.building_height("work/dsm.tif", "work/dtm_statistics.tif", footprints)
table = height.height_statistics("work/dsm.tif", "work/dtm_statistics.tif", footprints)
```

`building_height` returns `building_height`, `roof_elevation` and `ground_elevation`.
Heights below `min_height` become `NaN` with a warning. `min_height=None` keeps them.
