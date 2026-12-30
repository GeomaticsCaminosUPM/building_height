# %% [markdown]
# # Building heights without a surface model: San Francisco, Panama City
#
# [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/GeomaticsCaminosUPM/building_height/blob/main/examples/san_francisco_panama/san_francisco_panama.ipynb)
#
# `pygeofeatures` gives the footprints with the best mapped height. `building_height` estimates a height from global data, with its uncertainty, and compares both.

# %%
import sys

if "google.colab" in sys.modules:  # Colab: install the packages here
    # %pip install -q "building_height[visualization] @ git+https://github.com/GeomaticsCaminosUPM/building_height" "fancymaps[notebook,raster] @ git+https://github.com/CityScope/fancymaps@more-sources-and-layers"
    print("Packages installed.")

# %%
import logging
import urllib.request
import warnings
from pathlib import Path

import fancymaps as fm
import geopandas as gpd
import matplotlib.pyplot as plt
from pygeofeatures.buildings import load_buildings_by_priority

from building_height.remote.pipeline import run
from building_height.slenderness import slenderness

warnings.filterwarnings("ignore")
logging.disable(logging.ERROR)  # a source that is down is left out
DATA, OUTPUT = Path("data"), Path("data/results")
OUTPUT.mkdir(parents=True, exist_ok=True)
AREA = DATA / "panama_aoi.geojson"
if not AREA.exists():
    urllib.request.urlretrieve("https://raw.githubusercontent.com/GeomaticsCaminosUPM/building_height/main/examples/san_francisco_panama/data/panama_aoi.geojson", AREA)
area = gpd.read_file(AREA)

# %% [markdown]
# ## Heights

# %%
buildings = load_buildings_by_priority(area, cache_dir=OUTPUT / "cache").explode(ignore_index=True)
buildings["id"] = buildings.index.astype(str)
buildings = run(buildings, cache_dir=OUTPUT / "cache")
buildings["slenderness"] = slenderness(buildings, "height_estimate")
buildings.to_file(OUTPUT / "heights.gpkg")
print(f"{len(buildings)} buildings, {buildings['height_estimate'].notna().sum()} with an estimate")

# %% [markdown]
# ## Do the global sources agree with the map data?
#
# Mapped heights and floors of Overture and OSM against each global source. The line is a perfect match.

# %%
mapped = buildings[buildings["height_source"].isin(["overture", "osm"])]
sources = {"height_gem15": "GEM-15", "height_gba": "GlobalBuildingAtlas", "height_ghsl": "GHS-BUILT-H"}
sources = {c: name for c, name in sources.items() if mapped[c].notna().any()}
fig, axes = plt.subplots(1, len(sources), figsize=(4 * len(sources), 4), sharex=True, sharey=True, squeeze=False)
top = mapped[["height_m", *sources]].max().max()
for ax, (column, name) in zip(axes[0], sources.items()):
    ax.plot([0, top], [0, top], color="#8a8f98", lw=1)
    ax.scatter(mapped["height_m"], mapped[column], s=12, alpha=0.5, color="#0072b2", linewidths=0)
    ax.set(title=f"{name}, {mapped[column].notna().sum()} buildings", xlabel="Mapped height (m)")
    ax.spines[["top", "right"]].set_visible(False)
axes[0, 0].set_ylabel("Height of the source (m)")
fig.savefig(OUTPUT / "sources.jpg", dpi=150, bbox_inches="tight")

# %% [markdown]
# ## Map

# %%
popup = ["height_estimate", "height_stderr", *sources, "height_m", "height_source", "slenderness"]
height = fm.ColorBy("height_estimate", ramp="viridis", label="Height", unit="m")
slender = fm.ColorBy("slenderness", ramp="cividis", label="Slenderness")
m = fm.Map(title="San Francisco, Panama City", terrain=True)
m.add(fm.Buildings(buildings, height="height_estimate", color=height, name="Buildings", popup=popup))
m.add(fm.View("Height", color={"Buildings": height}, three_d=True), fm.View("Slenderness", color={"Buildings": slender}, three_d=True))
m.save(OUTPUT / "map.html")
m
