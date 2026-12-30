"""Input and output steps shared by the ground filters.

Every filter answers one question, which pixels are ground. Reading the DSM,
leaving out footprints and pits, and interpolating the ground pixels into a
surface are the same for all and live here.
"""

from __future__ import annotations

from dataclasses import dataclass

import geopandas as gpd
import numpy as np
import scipy.ndimage
from scipy.interpolate import LinearNDInterpolator

from .. import defaults
from .._raster import projected_bounds, read_on_grid, resolve_nodata
from ._building_mask import rasterize_building_mask
from ._depressions import deep_depressions
from ._refine import _smooth_preserving_nodata


@dataclass
class Scene:
    """A DSM ready to be filtered.

    Attributes:
        dsm (np.ndarray): Elevation on the working grid, ``NaN`` without data.
        usable (np.ndarray): Pixels that may be ground: with data, outside footprints and pits.
        surface (np.ndarray): ``dsm`` with the other pixels interpolated, so a filter never sees a gap.
        resolution (tuple[float, float]): ``(x, y)`` pixel size in metres.
        bounds (gpd.GeoSeries): Extent of the grid.
        nodata (float): Value for output pixels without data.
    """

    dsm: np.ndarray
    usable: np.ndarray
    surface: np.ndarray
    resolution: tuple[float, float]
    bounds: gpd.GeoSeries
    nodata: float

    @property
    def cell(self) -> float:
        """Pixel size in metres."""
        return float(min(self.resolution))


def fill_gaps(values: np.ndarray, known: np.ndarray) -> np.ndarray:
    """Linear interpolation of the unknown pixels from the known ones around each gap.

    Args:
        values (np.ndarray): 2-D array.
        known (np.ndarray): Boolean mask of the pixels to keep.

    Returns:
        np.ndarray: Array without gaps. Outside the hull of the known pixels it takes the nearest one.

    Raises:
        ValueError: If fewer than 3 pixels are known.
    """
    if known.sum() < 3:
        raise ValueError("Not enough ground pixels to build a DTM.")
    result = np.where(known, values, np.nan)
    gaps = ~known
    if not gaps.any():
        return result
    nearest = scipy.ndimage.distance_transform_edt(gaps, return_distances=False, return_indices=True)
    result[gaps] = values[tuple(index[gaps] for index in nearest)]
    rim = known & scipy.ndimage.binary_dilation(gaps, np.ones((3, 3)))
    points = np.argwhere(rim).astype(float)
    if len(points) >= 3 and np.linalg.matrix_rank(points - points[0]) == 2:
        linear = LinearNDInterpolator(points, values[rim])(np.argwhere(gaps))
        inside = np.isfinite(linear)
        result[tuple(np.argwhere(gaps)[inside].T)] = linear[inside]
    return result


def load_scene(
    dsm_path: str,
    resolution: tuple[float, float],
    footprints: gpd.GeoSeries | None,
    buffer: float,
    max_depression_depth: float | None,
    nodata: float | None,
    area_of_interest: gpd.GeoSeries | None,
) -> Scene:
    """Read a DSM and leave out what cannot be ground.

    Args:
        dsm_path (str): Path to the DSM raster.
        resolution (tuple[float, float]): ``(x, y)`` working resolution in metres.
        footprints (gpd.GeoSeries | None): Building footprints to leave out.
        buffer (float): Distance (metres) added around every footprint.
        max_depression_depth (float | None): Closed depressions deeper than this
            (metres) are left out. ``None`` keeps them.
        nodata (float | None): Nodata value of the DSM (auto-resolved if ``None``).
        area_of_interest (gpd.GeoSeries | None): Optional area.

    Returns:
        Scene: The prepared DSM.
    """
    nodata = resolve_nodata(dsm_path, nodata)
    bounds = projected_bounds(dsm_path, area_of_interest)
    dsm = read_on_grid(dsm_path, bounds, resolution, nodata=nodata)
    rows, cols = dsm.shape
    usable = np.isfinite(dsm) & ~rasterize_building_mask(footprints, bounds, (cols, rows), buffer)
    if max_depression_depth is not None:
        usable &= ~deep_depressions(dsm, usable, resolution, max_depression_depth)
    return Scene(dsm, usable, fill_gaps(dsm, usable), resolution, bounds, nodata)


def dtm_from_ground(scene: Scene, ground: np.ndarray, smooth: bool, smoothing_sigma: float) -> np.ndarray:
    """Interpolate the ground pixels into a DTM.

    Args:
        scene (Scene): The prepared DSM.
        ground (np.ndarray): Boolean mask of the ground pixels.
        smooth (bool): Whether to Gaussian-smooth the result.
        smoothing_sigma (float): Gaussian sigma in metres.

    Returns:
        np.ndarray: The DTM, ``scene.nodata`` far from any DSM data.
    """
    dtm = fill_gaps(scene.dsm, ground & scene.usable)
    if smooth:
        dtm = _smooth_preserving_nodata(dtm, scene.resolution, smoothing_sigma)
    far = scipy.ndimage.distance_transform_edt(~np.isfinite(scene.dsm)) * scene.cell > defaults.DTMFilter.MAX_GAP
    dtm[far] = scene.nodata
    return dtm
