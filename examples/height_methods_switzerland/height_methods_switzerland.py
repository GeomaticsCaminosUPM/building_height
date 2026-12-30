# %% [markdown]
# # Building heights in Switzerland
#
# [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/GeomaticsCaminosUPM/building_height/blob/main/examples/height_methods_switzerland/height_methods_switzerland.ipynb)
#
# Ground methods, global elevation models and public building datasets, against the public 0.5 m surface and ground of swisstopo. One square kilometre in Basel and one in St. Gallen.

# %%
import sys

if "google.colab" in sys.modules:  # Colab: install the packages here
    # %pip install -q "building_height[visualization,bulldozer] @ git+https://github.com/GeomaticsCaminosUPM/building_height" "fancymaps[notebook,raster] @ git+https://github.com/CityScope/fancymaps@more-sources-and-layers"
    print("Packages installed.")

# %%
import warnings
from pathlib import Path

import geopandas as gpd
import pandas as pd
import requests
import shapely
from pygeofeatures.buildings import load
from pygeofeatures.terrain.worldwide import copernicus_dem, fabdem, gedtm30, gem15

from building_height import height
from building_height import visualization as vis
from building_height.comparison import Surface, compare, ground_errors, public_heights
from building_height.validation import height_errors

warnings.filterwarnings("ignore")
DATA, OUTPUT = Path("data"), Path("data/results")
CITIES = {"Basel": (2611, 1267), "St. Gallen": (2746, 1254)}  # kilometre squares of the Swiss grid (EPSG:2056)
NAMES = {"gba": "GlobalBuildingAtlas", "overture": "Overture", "osm": "OSM", "microsoft": "Microsoft"}
COLORS = {"Swiss 0.5 m": "#0072b2", "GEM-15": "#d55e00", "Copernicus": "#8a8f98", "GlobalBuildingAtlas": "#e69f00", "Overture": "#cc79a7", "OSM": "#009e73", "Microsoft": "#000000"}


def swisstopo(collection: str, tile: tuple[int, int]) -> Path:
    """Newest 0.5 m GeoTIFF of a kilometre square."""
    path = DATA / f"ch.swisstopo.{collection}_{tile[0]}-{tile[1]}.tif"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        middle = gpd.GeoSeries([shapely.Point(tile[0] * 1000 + 500, tile[1] * 1000 + 500)], crs=2056)
        url = f"https://data.geo.admin.ch/api/stac/v1/collections/ch.swisstopo.{collection}/items"
        items = requests.get(url, params={"bbox": ",".join(map(str, middle.buffer(50).to_crs(4326).total_bounds))}, timeout=60).json()["features"]
        links = [a["href"] for i in items for name, a in i["assets"].items() if name.endswith(".tif") and "_0.5_" in name]
        path.write_bytes(requests.get(max(links), timeout=300).content)
    return path

# %% [markdown]
# ## Heights
#
# Height is a surface minus a ground. The Swiss surface is tried with every ground method. GEM-15 and Copernicus use a published ground. The reference is the median height of each roof.

# %%
buildings, reference, heights, ground = {}, {}, {}, {}
for city, (east, north) in CITIES.items():
    square = gpd.GeoDataFrame(geometry=[shapely.box(east * 1000, north * 1000, east * 1000 + 1000, north * 1000 + 1000)], crs=2056)
    shapes = load("overture", square, DATA)[["geometry"]].to_crs(2056)
    shapes = shapes[shapes.within(square.geometry.iloc[0]) & (shapes.area > 30)].reset_index(drop=True)
    surface, true_ground = swisstopo("swisssurface3d-raster", (east, north)), swisstopo("swissalti3d", (east, north))

    box, folder = tuple(square.buffer(100).to_crs(4326).total_bounds), OUTPUT / city.replace(" ", "_")
    grounds = {"FABDEM": fabdem.download(box, DATA), "GEDTM30": gedtm30.download(box, DATA), "GEM-15 ground": gem15.download(box, DATA, band="dtm")}
    fine = compare({"Swiss 0.5 m": Surface(surface, grounds, align=True)}, shapes, folder, statistic="height_median")
    coarse = compare({
        "GEM-15": Surface(gem15.download(box, DATA, band="dsm"), {"GEM-15 ground": grounds["GEM-15 ground"]}),
        "Copernicus": Surface(copernicus_dem.download(box, DATA), {"FABDEM": grounds["FABDEM"]}),
    }, shapes, folder, methods=())

    buildings[city] = shapes
    reference[city] = height.height_statistics(str(surface), str(true_ground), shapes)["height_median"]
    ground[city] = ground_errors({name: path for (_, name), path in fine.ground_paths.items()}, true_ground, shapes)
    heights[city] = pd.concat([fine.heights["Swiss 0.5 m"]["cloth"].rename("Swiss 0.5 m"), coarse.heights.droplevel("ground", axis=1), public_heights(shapes, DATA).rename(columns=NAMES)], axis=1)

# %% [markdown]
# ## Which ground method is best?
#
# `cloth`, with an error of about half a metre.

# %%
ground = pd.DataFrame(ground)
ground = ground.loc[ground.mean(axis=1).sort_values(ascending=False).index]
ax = ground.plot.barh(figsize=(8, 4.5), color=["#0072b2", "#d55e00"], width=0.75)
ax.set_xlabel("Mean absolute error of the ground under the buildings (m)")
ax.spines[["top", "right"]].set_visible(False)
ax.figure.savefig(OUTPUT / "ground.jpg", dpi=150, bbox_inches="tight")

# %% [markdown]
# ## Which source is best?
#
# The 0.5 m surface. The global sources are several metres too low in these old towns. `n` is the number of buildings with a height.

# %%
every, truth = pd.concat(heights, ignore_index=True), pd.concat(reference, ignore_index=True)
fig = vis.error_dots(height_errors(every, truth), colors=COLORS)
fig.savefig(OUTPUT / "sources.jpg", dpi=150)

# %% [markdown]
# The same on exactly the buildings of each dataset.

# %%
ax = vis.same_buildings_dots(every, truth, [name for name in NAMES.values() if name in every], COLORS)
ax.figure.savefig(OUTPUT / "same_buildings.jpg", dpi=150)

# %% [markdown]
# ## Map

# %%
m = vis.method_map(buildings["St. Gallen"], heights["St. Gallen"], reference["St. Gallen"], reference_label="Swiss survey")
m.save(OUTPUT / "map.html")
m
