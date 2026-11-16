"""Drone DSM -> 4 DTMs -> building heights, Ensanche Quisqueya (Santo Domingo).

Script version of ``drone_santo_domingo.ipynb``. Run from the repository root::

    uv run python examples/drone_santo_domingo/drone_santo_domingo.py
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import pandas as pd

from building_height import pipeline
from building_height.remote.sources.gba import sample_gba_height
from building_height.validation import compare_heights

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
CACHE = DATA / "_cache"  # downloads (OSM, FABDEM, GBA), not in git
OUT = HERE / "output"  # not in git

DSM = DATA / "dsm.tif"  # drone DSM, 0.5 m, UTM 19N
FOOTPRINTS = DATA / "ensanche_quisqueya_footprints.gpkg"  # id, survey_n_floors


def main() -> None:
    """Run the example and write everything to ``output/``."""
    footprints = gpd.read_file(FOOTPRINTS)

    print("1. DTMs and heights, 4 methods")
    result = pipeline.drone_heights(
        DSM, footprints, OUT,
        method_kwargs={
            "streets": {"osm_extract_path": str(CACHE / "osm_ensanche_quisqueya.osm")},
            "global": {"source": "fabdem", "cache_dir": CACHE / "global_dem"},
        },
    )

    print("2. GlobalBuildingAtlas heights")
    gba = sample_gba_height(footprints[["id", "geometry"]], cache_dir=CACHE / "gba")

    heights = result.heights
    heights.insert(heights.columns.get_loc("survey_n_floors") + 1, "gba_height", heights["id"].map(gba))
    height_columns = ["gba_height"] + [f"{m}_height" for m in pipeline.METHODS]
    heights[height_columns] = heights[height_columns].round(2)
    heights.to_file(OUT / "ensanche_quisqueya_heights.gpkg", layer="heights", driver="GPKG")
    result.statistics.insert(0, "id", footprints["id"])
    result.statistics.to_file(OUT / "ensanche_quisqueya_height_statistics.gpkg", layer="height_statistics", driver="GPKG")

    print("3. Agreement with the survey floors and GBA")
    table = compare_heights(heights[height_columns], reference_floors=heights["survey_n_floors"], reference_heights=heights["gba_height"])
    table.to_csv(OUT / "evaluation.csv")
    with pd.option_context("display.width", 250, "display.max_columns", 20, "display.float_format", "{:.3f}".format):
        print(table)
    print(f"\nOutputs in {OUT}")


if __name__ == "__main__":
    main()
