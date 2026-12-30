# Roofs

```python
from building_height import roof_gradient, roof_parts

parts = roof_parts.roof_parts("work/dsm.tif", footprints)
pitch = roof_gradient.classify_roof_direction(parts)
steepness = roof_gradient.median_gradient("work/dsm.tif", footprints.geometry)
```

| Function | Result |
|---|---|
| `roof_parts` | one polygon per part with `building_id`, `height`, `gradient`, `direction` |
| `part_statistics` | adds the planar `area` of each part |
| `classify_roof_direction` | `flat`, `single_pitch`, `gable`, `hip` or `complex` per building |
| `median_gradient` | one steepness value per footprint |

The `height` of a part is its median DSM elevation, not a height above ground.
