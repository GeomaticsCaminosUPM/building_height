# Installation

Python 3.11.5 or later.

```bash
pip install "building_height @ git+https://github.com/GeomaticsCaminosUPM/building_height"
uv add git+https://github.com/GeomaticsCaminosUPM/building_height
```

| Extra | For |
|---|---|
| `visualization` | maps (`fancymaps`) and the example notebooks |
| `remote` | heights from public data |
| `bulldozer` | the ground filter `dtm.from_bulldozer` |
| `test` | tests |

```bash
pip install "building_height[visualization,remote] @ git+https://github.com/GeomaticsCaminosUPM/building_height"
```

In a clone:

```bash
uv sync --extra visualization --extra remote
```

## Network

| Data | Read by |
|---|---|
| OSM streets | [pygeofeatures](https://github.com/CityScope/pyGeoFeatures) |
| GEM-15, GlobalBuildingAtlas, GHS-BUILT-H and Copernicus GLO-30 of `building_height.remote`, global elevation models | [pygeofeatures](https://github.com/CityScope/pyGeoFeatures) |
| footprints | [pygeofeatures](https://github.com/CityScope/pyGeoFeatures) |
