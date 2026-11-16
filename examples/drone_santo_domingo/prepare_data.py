"""Rebuild ``data/dsm.tif`` (0.5 m, UTM, ~13 MB) from the original 10 cm drone DSM.

Only needed to regenerate the committed DSM. The original
(``data/_raw/dsm_10cm.tif``, 652 MB) is not in git. Run from the repository root::

    uv run python examples/drone_santo_domingo/prepare_data.py
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd

from building_height.preprocessing import area_of_interest, prepare_dsm

DATA = Path(__file__).resolve().parent / "data"

if __name__ == "__main__":
    footprints = gpd.read_file(DATA / "ensanche_quisqueya_footprints.gpkg")
    utm = footprints.estimate_utm_crs()
    area = area_of_interest(footprints, margin=150, crs=utm)
    prepare_dsm(DATA / "_raw" / "dsm_10cm.tif", DATA / "dsm.tif", resolution=0.5, crs=utm, area_of_interest=area, overwrite=True)
