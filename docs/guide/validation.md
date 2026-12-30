# Validation and maps

## Compare with a survey

```python
from building_height import validation

scores = validation.compare_heights(result.heights[["statistics_height", "buildings_height"]],
                                    reference_floors=footprints["survey_nFloors"])
```

The metrics are described in [How it works](../theory/index.md#validation).

With a reference height in metres:

```python
errors = validation.height_errors(result.heights[["cloth_height"]], reference=footprints["lidar_height"])
```

## Compare surfaces and grounds

`comparison.compare` gives the height of every building with every surface and every ground. Surfaces with pixels over 5 m go through `pygeofeatures.buildings.unmix.unmix_heights`, which solves together the buildings that share pixels.

```python
from building_height.comparison import Surface, compare, public_heights
from building_height import visualization as vis

surfaces = {"Drone": Surface("dsm.tif", {"FABDEM": "fabdem.tif"}, align=True), "GEM-15": Surface("gem15_dsm.tif", {"GEM-15 ground": "gem15_dtm.tif"})}
result = compare(surfaces, footprints, "work", methods=("cloth", "statistics"))
datasets = public_heights(footprints, "cache")  # Overture, OSM, GlobalBuildingAtlas and Microsoft

errors = validation.height_errors(datasets, reference)
vis.ground_dots(validation.height_errors(result.heights, reference), errors)
vis.method_map(footprints, datasets, reference).save("methods.html")
```

| Function | Shows |
|---|---|
| `error_dots` | rank of the estimates, one panel per measure |
| `same_buildings_dots` | every estimate on exactly the buildings that each dataset covers |
| `ground_dots` | error of each surface with each ground, with the datasets as lines |
| `height_scatter` | estimated against reference height |
| `height_profile` | height above ground along a line |
| `method_map` | map to choose the source, and its height or its error |

The notebook [Ground methods and surfaces compared](../examples/height_methods_switzerland.ipynb) runs it on public data.

## Map of two or three methods

Needs the `visualization` extra. The map is a [fancymaps](https://github.com/CityScope/fancymaps) `Map`.

```python
from building_height.visualization import height_comparison_map

m = height_comparison_map(result.heights, column_a="statistics_height", column_b="buildings_height",
                          label_a="Statistics", label_b="Buildings")
m.save("heights.html")
```

It has one view per value and per difference. `points_a`, `points_b` and `points_c` add ground points.
