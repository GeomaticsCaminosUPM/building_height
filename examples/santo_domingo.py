"""Compare all three DTM methods and their resulting building heights on Santo Domingo.

Uses the bundled DSM and building footprints (``examples/data/``), downloads
the real OSM street network for the area (via the OSM API, see
``building_height._osm``, not Overpass), computes a DTM with **all three**
methods -- :func:`building_height.dtm.from_streets`,
:func:`building_height.dtm.from_statistics` and
:func:`building_height.dtm.from_buildings` -- and then computes building
height (only the height, no roof segmentation) against each DTM, so the
methods can be compared side by side. The DTM ground seed points behind each
method are kept too, and the whole comparison -- values, the streets/statistics
difference, and every method's seed points -- is rendered as an interactive
folium map.

DSM resolution: the full-resolution ``dsm.tif`` is large; ``dsm_medium_res.tif``
and ``dsm_low_res.tif`` are lighter pre-downsampled alternatives kept in the
same folder for faster iteration. The highest-resolution one actually present
is used automatically.

Run with (the ``visualization`` extra installs ``folium``):

    uv sync --extra visualization
    python examples/santo_domingo.py
"""

from pathlib import Path

import geopandas as gpd

from building_height import dtm, height
from building_height._raster import resolve_nodata, save_raster
from building_height.visualization import height_comparison_map

DATA_DIR = Path(__file__).resolve().parent / "data"
OUT_DIR = Path(__file__).resolve().parent / "output" / "santo_domingo"

# Preferred-to-fallback order: full resolution first, then progressively
# lighter pre-downsampled alternatives.
_DSM_CANDIDATES = ["dsm.tif", "dsm_medium_res.tif", "dsm_low_res.tif"]


def _find_dsm_path() -> str:
    for name in _DSM_CANDIDATES:
        candidate = DATA_DIR / name
        if candidate.exists():
            return str(candidate)
    raise FileNotFoundError(f"None of {_DSM_CANDIDATES} found in {DATA_DIR}")


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    dsm_path = _find_dsm_path()
    print(f"Using DSM: {dsm_path}")

    footprints = gpd.read_file(DATA_DIR / "sd_footprints.gpkg")
    footprints = footprints.explode(index_parts=False).reset_index(drop=True)
    footprints = footprints.to_crs(footprints.estimate_utm_crs())

    resolution = (1.0, 1.0)
    aoi = gpd.GeoSeries([footprints.union_all().buffer(100)], crs=footprints.crs)

    # Resolve once and reuse everywhere, so the value baked into each DTM's
    # invalid pixels always matches the nodata tag written to its GeoTIFF.
    nodata = resolve_nodata(dsm_path)

    print("Computing DTM with method A (OSM streets)...")
    dtm_streets, points_streets = dtm.from_streets(
        dsm_path,
        resolution=resolution,
        footprints=footprints.geometry,
        area_of_interest=aoi,
        nodata=nodata,
        osm_extract_path=str(OUT_DIR / "streets.osm"),
        return_points=True,
    )
    dtm_streets_path = str(OUT_DIR / "dtm_streets.tif")
    save_raster(dtm_streets_path, dtm_streets, bounds=aoi, nodata=nodata)

    print("Computing DTM with method B (sliding-window ground percentile)...")
    dtm_stats, points_stats = dtm.from_statistics(
        dsm_path, resolution=resolution, footprints=footprints.geometry, area_of_interest=aoi, nodata=nodata, return_points=True
    )
    dtm_stats_path = str(OUT_DIR / "dtm_statistics.tif")
    save_raster(dtm_stats_path, dtm_stats, bounds=aoi, nodata=nodata)

    print("Computing DTM with method C (per-building footprint ring)...")
    dtm_buildings, points_buildings = dtm.from_buildings(
        dsm_path, footprints, resolution=resolution, area_of_interest=aoi, nodata=nodata, return_points=True
    )
    dtm_buildings_path = str(OUT_DIR / "dtm_buildings.tif")
    save_raster(dtm_buildings_path, dtm_buildings, bounds=aoi, nodata=nodata)

    print(
        f"Streets DTM ground points: {len(points_streets)}; "
        f"statistics DTM ground points: {len(points_stats)}; "
        f"buildings DTM ground points: {len(points_buildings)}"
    )

    # min_height=None keeps raw (possibly negative/implausible) values instead
    # of nulling them: the map flags negative heights in red rather than
    # hiding them, which is more useful for a method-comparison/QA tool.
    print("Computing building height against each DTM...")
    height_streets = height.building_height(dsm_path, dtm_streets_path, footprints, resolution=resolution, nodata=nodata, min_height=None)["building_height"]
    height_stats = height.building_height(dsm_path, dtm_stats_path, footprints, resolution=resolution, nodata=nodata, min_height=None)["building_height"]
    height_buildings = height.building_height(dsm_path, dtm_buildings_path, footprints, resolution=resolution, nodata=nodata, min_height=None)["building_height"]

    comparison = footprints[[footprints.geometry.name]].copy()
    comparison["height_from_streets"] = height_streets
    comparison["height_from_statistics"] = height_stats
    comparison["height_from_buildings"] = height_buildings
    comparison["difference"] = comparison["height_from_streets"] - comparison["height_from_statistics"]

    out_path = OUT_DIR / "santo_domingo_height_comparison.gpkg"
    comparison.to_file(out_path, driver="GPKG")

    map_path = OUT_DIR / "santo_domingo_height_comparison_map.html"
    height_comparison_map(
        comparison,
        label_a="Building height - Streets DTM",
        label_b="Building height - Statistics DTM",
        short_label_a="Streets DTM",
        short_label_b="Statistics DTM",
        points_a=points_streets,
        points_b=points_stats,
        column_c="height_from_buildings",
        label_c="Building height - Buildings DTM",
        short_label_c="Buildings DTM",
        points_c=points_buildings,
    ).save(str(map_path))

    print(f"Wrote {out_path} and {map_path}")
    print(comparison[["height_from_streets", "height_from_statistics", "height_from_buildings", "difference"]].describe())


if __name__ == "__main__":
    main()
