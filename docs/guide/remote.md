# Heights from public data

`building_height.remote` estimates heights when there is no local DSM. It needs the `remote` extra.
It combines up to four sources per building.

| Source | What | Read by |
|---|---|---|
| GEM-15 | 15 m surface and ground models, CC BY 4.0 | pygeofeatures |
| GlobalBuildingAtlas | height per building, CC BY-NC 4.0 | pyGeoFeatures |
| GHS-BUILT-H | 100 m height grid, used where GBA has no value | pyGeoFeatures |
| Copernicus GLO-30 | 30 m surface model, used where GEM-15 has no value | pygeofeatures |

## Command line

Start from [`examples/remote_heights/config.yaml`](https://github.com/GeomaticsCaminosUPM/building_height/blob/main/examples/remote_heights/config.yaml).
Its paths are placeholders.

```bash
building-height-remote validate --config config.yaml
building-height-remote calibrate --config config.yaml
building-height-remote run --config config.yaml
```

| Command | What |
|---|---|
| `validate` | checks the config and input files, no network |
| `calibrate` | measures each source error against reference cities with a DSM |
| `run` | writes `buildings_height.gpkg`, `.csv` and `quality_report.md` |

Every option is in [`CliConfig`](../api/building_height/remote/config.md).

## Python

```python
from building_height.remote.pipeline import load_error_models, run
from pathlib import Path

models = load_error_models(Path("error_models.json"))
gdf = run("footprints.gpkg", output_dir=Path("output"), cache_dir=Path("cache"), error_models=models)
```

Without `error_models` the height is that of GEM-15 where it has one, and there is no bias correction.
`aoi=` downloads the footprints.

## Only GEM-15

```python
from pygeofeatures.buildings import source_heights

heights = source_heights(footprints, "gem15", "cache")  # metres, one per footprint
```

Give all the buildings of the area. The method shares the height of each pixel among them.

Gates, error model and fusion are in [How it works](../theory/index.md#heights-from-public-data-remote).
