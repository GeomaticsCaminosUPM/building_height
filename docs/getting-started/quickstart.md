# Quickstart

## Without local data

Needs the `remote` extra. Footprints are downloaded for the area.

```python
from building_height.remote.pipeline import run

gdf = run(aoi=(-79.5279, 8.9628, -79.4918, 9.0035), cache_dir="cache")  # bbox, polygon or file
gdf["height_estimate"]  # GEM-15, or fused GBA, GHS-BUILT-H and Copernicus height
```

The first run can download large tiles. See [Heights from public data](../guide/remote.md).

## With a DSM

```python
import geopandas as gpd
from building_height import pipeline
from building_height.preprocessing import prepare_dsm

footprints = gpd.read_file("footprints.gpkg")
dsm = prepare_dsm("drone_dsm.tif", "work/dsm.tif", resolution=0.5)
result = pipeline.drone_heights(dsm, footprints, output_dir="work")
result.heights  # footprints with one <method>_height column per DTM method
```
