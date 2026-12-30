# Final height of each building

`assign_heights` gives one height and one floor count per building. It uses your heights and the public ones, best source first.

```python
from building_height import PRIORITY, assign_heights

footprints["survey_nFloors"] = floors_of_my_survey
b = assign_heights(footprints, "cache", dsm="drone_dsm.tif")       # height, heightSource, nFloors, nFloorsSource
b = assign_heights(footprints, "cache", height_priority=["cadaster_height", *(c for c in PRIORITY if c != "cadaster_height")])
```

With `dsm` the height is measured on your surface model and written to `photo_height`. pyGeoFeatures gives the GEM-15, GBA and Microsoft heights of the buildings without a better one.

## Columns

| Column | Meaning |
|---|---|
| `<source>_height` | height in metres, below 2 m is invalid |
| `<source>_nFloors` | count of floors, below 1 is invalid |

## Default order

| Rank | Column | Source |
|---|---|---|
| 1 | `survey_height`, `survey_nFloors` | your survey |
| 2 | `cadaster_height` | cadaster |
| 3 | `photo_height` | drone, aerial photos or LiDAR |
| 4 | `cadaster_nFloors` | cadaster |
| 5 | `overture_height`, `osm_height` | map data |
| 6 | `overture_nFloors`, `osm_nFloors` | map data |
| 7 | `vantor_height` | Vantor files |
| 8 | `gem15_height`, `gba_height`, `microsoft_height` | global models |
| 9 | `ghsl_height` | average of a cell of about 100 m, only with `sources=(..., "ghsl")` |

A column of yours that is in no list goes first, with a warning. Name it in `height_priority` to give it another place.

## Metres per floor

Floors become metres with the mean height per floor of the buildings that have both values in a source of the same rank or better. It needs more than 50 such buildings. Otherwise a floor is 3 m. GEM-15, GBA and Microsoft are not used for it. Pass `floor_height=` to fix it.
