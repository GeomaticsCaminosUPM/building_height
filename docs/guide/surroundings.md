# Surroundings and slenderness

```python
from building_height import slenderness, surroundings

near = surroundings.from_local_terrain("work/dsm.tif", footprints)
street = surroundings.from_streets("work/dsm.tif", footprints)
ratio = slenderness.slenderness(buildings, height_column="building_height")
```

| Function | Result |
|---|---|
| `from_local_terrain` | `gradient` and `direction` of the ground around the footprint |
| `from_streets` | `gradient` and `direction` of the nearby streets, `pbf` reads your own `.osm.pbf` file |
| `slenderness` | height divided by the longer side of the footprint bounding box |

`direction` is the bearing of steepest ascent.
