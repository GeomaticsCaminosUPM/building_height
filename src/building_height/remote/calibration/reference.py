"""Runs building_height on a real, local, high-resolution DSM, treated
as the best available ground truth for calibrating the public/global
sources in error_model.py.

"Best available", not "certified true": this project's own
investigation of building_height (see README.md) found that the DSM's
own provenance (drone survey, LiDAR, satellite stereo) is not
documented anywhere in that package, including for its own bundled
Santo Domingo example. Treat this tier as the most trustworthy local
information available, not an independently validated survey.
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
from building_height.preprocessing import area_of_interest


def run_reference_building_height(
    dsm_path: str | Path,
    footprints: gpd.GeoDataFrame,
    resolution: tuple[float, float] = (1.0, 1.0),
) -> gpd.GeoDataFrame:
    """Run building_height's ``from_buildings`` DTM and height extraction on a local DSM.

    Args:
        dsm_path (str | Path): Path to the local high-resolution DSM.
        footprints (gpd.GeoDataFrame): Footprints with ``id`` and ``geometry``.
        resolution (tuple[float, float]): ``(x, y)`` pixel size in metres.

    Returns:
        gpd.GeoDataFrame: ``id`` and ``height_reference`` columns.
    """
    from building_height import dtm, height
    from building_height._raster import resolve_nodata, save_raster

    footprints_utm = footprints[["id", "geometry"]].to_crs(footprints.estimate_utm_crs()).copy()
    dsm_path = str(dsm_path)
    nodata = resolve_nodata(dsm_path)
    aoi = area_of_interest(footprints_utm, margin=100, crs=footprints_utm.crs)

    dtm_array = dtm.from_buildings(
        dsm_path, footprints_utm, resolution=resolution, area_of_interest=aoi, nodata=nodata
    )

    cache_dir = Path(dsm_path).parent / "_reference_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    dtm_path = cache_dir / "dtm_from_buildings.tif"
    save_raster(str(dtm_path), dtm_array, bounds=aoi, nodata=nodata)

    result = height.building_height(
        dsm_path, str(dtm_path), footprints_utm, resolution=resolution, nodata=nodata, min_height=0.0
    )
    result = result.rename(columns={"building_height": "height_reference"})
    return result[["id", "height_reference"]]
