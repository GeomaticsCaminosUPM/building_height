"""Heights of the same buildings from every combination of surface and ground model.

::

    surfaces = {"Drone": Surface("dsm.tif"), "GEM-15": Surface("gem15_dsm.tif", {"GEM-15 ground": "gem15_dtm.tif"})}
    result = compare(surfaces, footprints, "work", methods=("cloth", "pmf"))
    validation.height_errors(result.heights, reference)

A surface with small pixels gives the height of a roof directly. One with
pixels larger than the buildings goes through :mod:`pygeofeatures.buildings.unmix`.
"""

from __future__ import annotations

import time
import warnings
from collections.abc import Hashable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
import shapely
from pygeofeatures.buildings.unmix import cover_shares, unmix_heights
from rasterio.features import rasterize
from rasterio.warp import Resampling, reproject, transform_bounds

from . import dtm, height, pipeline
from ._raster import grid_transform, projected_bounds, read_on_grid, save_raster

__all__ = ["COARSE_PIXEL", "Comparison", "Surface", "compare", "ground_errors", "public_heights"]

COARSE_PIXEL = 5.0
"""Pixels larger than this (metres) mix several buildings."""

_NODATA = -32767.0


@dataclass
class Surface:
    """A surface model and the ground models made by others to use with it.

    Attributes:
        path (str | Path): DSM raster.
        grounds (dict[str, str | Path]): Ground rasters by name.
        align (bool): Shift those grounds to the surface (:func:`building_height.dtm.estimate_vertical_offset`).
            Needed when their vertical references differ, as with a drone.
        method_kwargs (dict[str, dict]): Arguments per DTM method.
    """

    path: str | Path
    grounds: dict[str, str | Path] = field(default_factory=dict)
    align: bool = False
    method_kwargs: dict[str, dict] = field(default_factory=dict)


@dataclass
class Comparison:
    """Result of :func:`compare`.

    Attributes:
        heights (pd.DataFrame): Height in metres. Rows are the buildings. Columns are ``(surface, ground)``.
        ground_paths (dict[tuple[str, str], Path]): GeoTIFF of every ground.
        seconds (dict[tuple[str, str], float]): Time to make each ground and its heights.
        failed (dict[tuple[str, str], str]): Reason of each combination without a result.
    """

    heights: pd.DataFrame
    ground_paths: dict[tuple[str, str], Path] = field(default_factory=dict)
    seconds: dict[tuple[str, str], float] = field(default_factory=dict)
    failed: dict[tuple[str, str], str] = field(default_factory=dict)


def _pixel_size(path: str | Path) -> float:
    """Pixel size of a raster in metres."""
    with rasterio.open(path) as src:
        if src.crs.is_projected:
            return float(max(src.res))
        area = gpd.GeoSeries([shapely.box(*transform_bounds(src.crs, 4326, *src.bounds))], crs=4326)
        west, south, east, north = area.to_crs(area.estimate_utm_crs()).total_bounds
        return float(max((east - west) / src.width, (north - south) / src.height))


def _coarse_heights(surface: str, ground: np.ndarray, bounds: gpd.GeoSeries, pixel: float, footprints: gpd.GeoSeries) -> np.ndarray:
    """Heights by unmixing the pixels of a coarse surface."""
    transform, _ = grid_transform(bounds, (pixel, pixel))
    above = read_on_grid(surface, bounds, (pixel, pixel)) - np.where(ground == _NODATA, np.nan, ground)
    shapes = shapely.make_valid(footprints.to_crs(bounds.crs).to_numpy())
    return unmix_heights(above, cover_shares(shapes, transform, above.shape))


def _ground(
    surface: Surface, name: str, footprints: gpd.GeoDataFrame, resolution: tuple[float, float], use_footprints: bool
) -> np.ndarray:
    """Ground array of one combination, on the grid of the surface."""
    path, known = str(surface.path), footprints if use_footprints else footprints.iloc[:0]
    if name in surface.grounds:
        return dtm.from_global(
            path, resolution, footprints.geometry, global_dem_path=str(surface.grounds[name]),
            vertical_offset="auto" if surface.align else None, nodata=_NODATA,
        )
    needs_footprints = name == "buildings"
    kwargs = surface.method_kwargs.get(name, {})
    return pipeline.compute_dtm(name, path, footprints if needs_footprints else known, resolution, **kwargs)[0]


def compare(
    surfaces: Mapping[str, Surface],
    footprints: gpd.GeoDataFrame,
    output_dir: str | Path,
    methods: Sequence[str] = ("streets", "statistics", "buildings", *pipeline.FILTERS),
    fine_resolution: float = 1.0,
    use_footprints: bool = True,
    statistic: str = "height",
) -> Comparison:
    """Height of every building with every surface and every ground.

    Args:
        surfaces (Mapping[str, Surface]): Surfaces by name.
        footprints (gpd.GeoDataFrame): Building footprints. Give all the buildings of the area.
        output_dir (str | Path): Folder for the ground rasters.
        methods (Sequence[str]): DTM methods to run on every surface, from
            :data:`building_height.pipeline.METHODS` and :data:`building_height.pipeline.FILTERS`.
        fine_resolution (float): Grid (metres) of the grounds of the fine surfaces. Coarse surfaces keep their own.
        use_footprints (bool): Whether the methods may use the footprints to find the ground.
        statistic (str): Column of :func:`building_height.height.height_statistics` taken as the height on the
            fine surfaces. ``height`` is the highest roof level. ``height_median`` compares better with coarse
            surfaces, which give the mean height of a roof.

    Returns:
        Comparison: Heights, rasters, times and failures. A combination that fails has no
            column in ``heights`` and its reason in ``failed``.
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    footprints = footprints.to_crs(footprints.estimate_utm_crs())
    columns: dict[tuple[str, str], np.ndarray] = {}
    result = Comparison(pd.DataFrame(index=footprints.index))
    for surface_name, surface in surfaces.items():
        pixel = _pixel_size(surface.path)
        coarse = pixel > COARSE_PIXEL
        side = round(pixel) if coarse else fine_resolution
        bounds = projected_bounds(str(surface.path))
        for name in (*surface.grounds, *methods):
            key, start = (surface_name, name), time.time()
            path = output_dir / f"{surface_name}_{name}.tif".replace(" ", "_")
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    ground = _ground(surface, name, footprints, (side, side), use_footprints)
                    ground = np.where(np.isfinite(ground) & (ground > -1000), ground, _NODATA)
                    save_raster(str(path), ground.astype("float32"), bounds, nodata=_NODATA)
                    if coarse:
                        columns[key] = _coarse_heights(str(surface.path), ground, bounds, side, footprints.geometry)
                    else:
                        columns[key] = height.height_statistics(str(surface.path), str(path), footprints, min_height=None)[statistic].to_numpy()
            except (ValueError, ImportError, RuntimeError) as error:
                result.failed[key] = f"{type(error).__name__}: {error}"
                continue
            result.ground_paths[key] = path
            result.seconds[key] = round(time.time() - start, 1)
    result.heights = pd.DataFrame(columns, index=footprints.index)
    if columns:
        result.heights.columns = pd.MultiIndex.from_tuples(columns, names=["surface", "ground"])
    return result


def ground_errors(
    ground_paths: Mapping[Hashable, str | Path], reference: str | Path, footprints: gpd.GeoDataFrame
) -> pd.Series:
    """Mean absolute error of ground rasters under the buildings.

    Args:
        ground_paths (Mapping[Hashable, str | Path]): Ground rasters by name, as in :attr:`Comparison.ground_paths`.
        reference (str | Path): Raster of the true ground.
        footprints (gpd.GeoDataFrame): Building footprints.

    Returns:
        pd.Series: Error in metres per ground.
    """
    errors = {}
    for name, path in ground_paths.items():
        with rasterio.open(path) as src:
            made, transform, crs = src.read(1, masked=True).filled(np.nan), src.transform, src.crs
        true = np.full(made.shape, np.nan, "float32")
        with rasterio.open(reference) as src:
            reproject(rasterio.band(src, 1), true, dst_transform=transform, dst_crs=crs, dst_nodata=np.nan, resampling=Resampling.average)
        under = rasterize(footprints.to_crs(crs).geometry, made.shape, transform=transform).astype(bool)
        errors[name] = float(np.nanmean(np.abs(made - true)[under]))
    return pd.Series(errors)


def public_heights(
    footprints: gpd.GeoDataFrame,
    cache_dir: str | Path,
    sources: Sequence[str] = ("overture", "osm", "gba", "microsoft"),
    floor_height: float = 3.0,
) -> pd.DataFrame:
    """Height that each public building dataset gives to the footprints.

    Args:
        footprints (gpd.GeoDataFrame): Building footprints.
        cache_dir (str | Path): Folder for the downloads.
        sources (Sequence[str]): Sources of :func:`pygeofeatures.buildings.source_heights`. ``"ghsl"`` is the average height of
            the buildings of a cell of about 100 m.
        floor_height (float): Metres per floor where a dataset has floors but no height.

    Returns:
        pd.DataFrame: One column per source with some value, in metres, on the index of ``footprints``.
    """
    from pygeofeatures.buildings import load, source_heights, source_values

    area = gpd.GeoDataFrame(geometry=[shapely.box(*footprints.to_crs(4326).total_bounds)], crs=4326)
    values = pd.DataFrame(index=footprints.index)
    for source in sources:
        try:
            if source in ("overture", "osm"):   # these also have floors
                found = source_values(footprints[[footprints.geometry.name]], {source: load(source, area, cache_dir)})
                values = values.join(found.drop(columns=footprints.geometry.name))
            else:
                values[f"{source}_height_m"] = source_heights(footprints, source, cache_dir)
        except Exception as error:  # noqa: BLE001 - a dataset that is down must not stop the others
            warnings.warn(f"{source} not used: {error}", stacklevel=2)
    out = pd.DataFrame(index=footprints.index)
    for source in sources:
        metres = values.get(f"{source}_height_m", pd.Series(np.nan, index=footprints.index)).astype(float)
        floors = values.get(f"{source}_floors_above", pd.Series(np.nan, index=footprints.index)).astype(float)
        column = metres.where(metres > 0).fillna(floors.where(floors > 0) * floor_height)
        if column.notna().any():
            out[source] = column
    return out
