"""Drone DSM -> DTM -> per-building height, for any DTM method.

==============  ===========================================  ==================================
``method``      DTM function                                  Ground from
==============  ===========================================  ==================================
``streets``     :func:`building_height.dtm.from_streets`      OSM streets, away from footprints
``statistics``  :func:`building_height.dtm.from_statistics`   60 m moving 5th  percentile
``buildings``   :func:`building_height.dtm.from_buildings`    ring around each footprint
``global``      :func:`building_height.dtm.from_global`       global DTM (FABDEM), aligned
``pmf`` ...     ground filters, see :data:`FILTERS`           pixels classified as ground
==============  ===========================================  ==================================

Example::

    dsm = prepare_dsm("drone_dsm.tif", "work/dsm.tif", resolution=0.5)
    result = pipeline.drone_heights(dsm, footprints, output_dir="work")
    result.heights   # footprints + <method>_height columns
"""

from __future__ import annotations

import time
import warnings
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import geopandas as gpd
import numpy as np

from . import defaults, dtm, height
from ._raster import projected_bounds, resolve_nodata, save_raster

__all__ = ["FILTERS", "METHODS", "DroneHeights", "compute_dtm", "drone_heights"]

METHODS: tuple[str, ...] = ("streets", "statistics", "buildings", "global")
"""DTM methods run by default, in the order of the methodology (1 to 4)."""

FILTERS: dict[str, Callable[..., np.ndarray]] = {
    "pmf": dtm.from_pmf,
    "smrf": dtm.from_smrf,
    "cloth": dtm.from_cloth,
    "progressive_tin": dtm.from_progressive_tin,
    "watershed": dtm.from_watershed,
    "bulldozer": dtm.from_bulldozer,
}
"""Ground filters, the other DTM methods."""


def compute_dtm(
    method: str,
    dsm_path: str,
    footprints: gpd.GeoDataFrame,
    resolution: tuple[float, float] = defaults.DTM.RESOLUTION,
    nodata: float | None = None,
    area_of_interest: gpd.GeoSeries | None = None,
    **kwargs,
) -> tuple[np.ndarray, gpd.GeoDataFrame | None, dict]:
    """Run one DTM method with a uniform signature.

    Args:
        method (str): One of :data:`METHODS` or :data:`FILTERS`.
        dsm_path (str): DSM raster path.
        footprints (gpd.GeoDataFrame): Building footprints (any CRS).
        resolution (tuple[float, float]): ``(x, y)`` DTM resolution in metres.
        nodata (float | None): DSM nodata (auto-resolved if ``None``).
        area_of_interest (gpd.GeoSeries | None): Optional extent (defaults to the DSM's).
        **kwargs (Any): Passed to the underlying ``dtm.from_*`` function.

    Returns:
        tuple[np.ndarray, gpd.GeoDataFrame | None, dict]: ``(dtm, seed_points, info)``:
            the DTM on the working grid, its ground points (``None`` for
            ``global`` and the filters) and extra information (``{"vertical_offset": ...}`` for ``global``).

    Raises:
        ValueError: If ``method`` is unknown.
    """
    common = dict(resolution=resolution, nodata=nodata, area_of_interest=area_of_interest)
    if method == "streets":
        array, points = dtm.from_streets(dsm_path, footprints=footprints.geometry, return_points=True, **common, **kwargs)
        return array, points, {}
    if method == "statistics":
        array, points = dtm.from_statistics(dsm_path, footprints=footprints.geometry, return_points=True, **common, **kwargs)
        return array, points, {}
    if method == "buildings":
        array, points = dtm.from_buildings(dsm_path, footprints, return_points=True, **common, **kwargs)
        return array, points, {}
    if method == "global":
        array, offset = dtm.from_global(dsm_path, footprints=footprints.geometry, return_offset=True, **common, **kwargs)
        return array, None, {"vertical_offset": offset}
    if method in FILTERS:
        return FILTERS[method](dsm_path, footprints=footprints.geometry, **common, **kwargs), None, {}
    raise ValueError(f"Unknown DTM method {method!r}; choose from {(*METHODS, *FILTERS)}.")


@dataclass
class DroneHeights:
    """Result of :func:`drone_heights`.

    Attributes:
        heights (gpd.GeoDataFrame): Input footprints plus one ``<method>_height`` column per method (metres).
        statistics (gpd.GeoDataFrame): Input footprints plus ``<method>_<statistic>`` for every
            column of :data:`building_height.height.HEIGHT_STATISTICS`.
        dtm_paths (dict[str, Path]): GeoTIFF of each method's DTM.
        seed_paths (dict[str, Path]): GeoPackage of each method's ground seed points (QA).
        info (dict[str, dict]): Per-method extra information (e.g. the global DTM
            vertical offset) and runtime.
    """

    heights: gpd.GeoDataFrame
    statistics: gpd.GeoDataFrame
    dtm_paths: dict[str, Path] = field(default_factory=dict)
    seed_paths: dict[str, Path] = field(default_factory=dict)
    info: dict[str, dict] = field(default_factory=dict)


def drone_heights(
    dsm_path: str | Path,
    footprints: gpd.GeoDataFrame,
    output_dir: str | Path,
    methods: tuple[str, ...] | list[str] = METHODS,
    dtm_resolution: tuple[float, float] = defaults.DTM.RESOLUTION,
    stats_resolution: tuple[float, float] = defaults.Height.STATS_RESOLUTION,
    method_kwargs: dict[str, dict] | None = None,
    stats_kwargs: dict | None = None,
    area_of_interest: gpd.GeoSeries | None = None,
    nodata: float | None = None,
    verbose: bool = True,
) -> DroneHeights:
    """Compute and save a DTM with each method, then per-footprint heights against each.

    For every ``method``: build the DTM (:func:`compute_dtm`), write it to
    ``output_dir/dtm_<method>.tif`` (and its seed points to
    ``dtm_seeds_<method>.gpkg``), then compute ``DSM - DTM`` statistics per
    footprint (:func:`building_height.height.height_statistics`). The robust
    roof height becomes the ``<method>_height`` column.

    Args:
        dsm_path (str | Path): DSM raster (ideally from
            :func:`building_height.preprocessing.prepare_dsm`).
        footprints (gpd.GeoDataFrame): Building footprints (any CRS; returned in their own CRS).
        output_dir (str | Path): Directory for the DTM rasters and seed points.
        methods (tuple[str, ...] | list[str]): Methods to run, from :data:`METHODS` and :data:`FILTERS`.
        dtm_resolution (tuple[float, float]): DTM pixel size in metres.
        stats_resolution (tuple[float, float]): Grid of the ``DSM - DTM`` statistics in metres.
        method_kwargs (dict[str, dict] | None): Per-method keyword arguments, e.g.
            ``{"global": {"source": "fabdem"}, "streets": {"pbf": "cache/region.osm.pbf"}}``.
        stats_kwargs (dict | None): Keyword arguments for
            :func:`building_height.height.height_statistics`.
        area_of_interest (gpd.GeoSeries | None): Optional DTM extent (defaults to the DSM's).
        nodata (float | None): DSM nodata (auto-resolved if ``None``).
        verbose (bool): Print progress.

    Returns:
        DroneHeights: Heights, statistics and output paths.
    """
    dsm_path = str(dsm_path)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    method_kwargs = method_kwargs or {}
    stats_kwargs = {"min_height": None, **(stats_kwargs or {})}
    nodata = resolve_nodata(dsm_path, nodata)
    if nodata is None or np.isnan(nodata):
        nodata = -32767.0

    footprints_utm = footprints.to_crs(footprints.estimate_utm_crs())
    bounds = projected_bounds(dsm_path, area_of_interest)
    heights = footprints.copy()
    statistics = footprints[[footprints.geometry.name]].copy()
    result = DroneHeights(heights=heights, statistics=statistics)

    for method in methods:
        start = time.time()
        array, points, info = compute_dtm(
            method, dsm_path, footprints_utm, resolution=dtm_resolution, nodata=nodata,
            area_of_interest=area_of_interest, **method_kwargs.get(method, {}),
        )
        path = output_dir / f"dtm_{method}.tif"
        save_raster(str(path), array.astype("float32"), bounds=bounds, nodata=nodata)
        result.dtm_paths[method] = path
        if points is not None and len(points):
            seed_path = output_dir / f"dtm_seeds_{method}.gpkg"
            points.to_file(seed_path, driver="GPKG")
            result.seed_paths[method] = seed_path

        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            stats = height.height_statistics(dsm_path, str(path), footprints_utm, resolution=stats_resolution, **stats_kwargs)
        heights[f"{method}_height"] = stats["height"].to_numpy()
        for column in stats.columns:
            statistics[f"{method}_{column}"] = stats[column].to_numpy()

        info["seconds"] = round(time.time() - start, 1)
        result.info[method] = info
        if verbose:
            extra = "".join(f", {k}={v:+.2f}" if isinstance(v, float) and k != "seconds" else "" for k, v in info.items())
            print(f"  {method:10s} DTM + heights in {info['seconds']:5.1f} s{extra}")
    return result
