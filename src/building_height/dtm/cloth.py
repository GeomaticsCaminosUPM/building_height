"""Cloth ground filter, after the cloth simulation filter CSF (Zhang et al., 2016).

The DSM is turned upside down and a cloth falls on it. The cloth touches the
ground and bridges the objects, which are now holes. Pixels close to the
cloth are ground.

CSF simulates the fall in time. Here the cloth is computed at rest, from a
coarse grid to a fine one, which gives the same kind of surface in fewer
steps. Its stiffness is given as the depth it sinks into an object of a known size.
"""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import scipy.ndimage

from .. import defaults
from ._ground import dtm_from_ground, load_scene

_NEIGHBOURS = np.array([[1, 1, 1], [1, 0, 1], [1, 1, 1]]) / 8.0


def _shrink(surface: np.ndarray, factor: int) -> np.ndarray:
    """Lowest value of every block of ``factor`` by ``factor`` pixels."""
    rows, cols = surface.shape
    padded = np.pad(surface, ((0, -rows % factor), (0, -cols % factor)), mode="edge")
    return padded.reshape(padded.shape[0] // factor, factor, -1, factor).min(axis=(1, 3))


def _resample(values: np.ndarray, shape: tuple[int, int], ratio: float) -> np.ndarray:
    """Bilinear values at the pixel centres of a grid ``ratio`` times finer."""
    rows = (np.arange(shape[0]) + 0.5) / ratio - 0.5
    cols = (np.arange(shape[1]) + 0.5) / ratio - 0.5
    grid = np.meshgrid(rows, cols, indexing="ij")
    return scipy.ndimage.map_coordinates(values, grid, order=1, mode="nearest")


def drape_cloth(
    surface: np.ndarray, cell: float, cloth_resolution: float, object_size: float, max_sag: float, iterations: int
) -> np.ndarray:
    """Cloth at rest under a surface.

    Args:
        surface (np.ndarray): 2-D elevation without gaps.
        cell (float): Pixel size in metres.
        cloth_resolution (float): Spacing of the cloth particles in metres.
        object_size (float): Width (metres) of the objects to bridge.
        max_sag (float): Depth (metres) the cloth enters an object of that width.
        iterations (int): Iterations per level.

    Returns:
        np.ndarray: Elevation of the cloth on the grid of ``surface``, never above its lowest pixels.
    """
    finest = max(1, int(round(cloth_resolution / cell)))
    levels = [finest]
    while levels[-1] * cell < object_size and min(surface.shape) // (levels[-1] * 2) >= 4:
        levels.append(levels[-1] * 2)
    # A round cloth with curvature c sinks c w^2 / 16. The mean of 8 neighbours at
    # distance d sees 3/8 c d^2.
    lift = 0.375 * 16 * max_sag / object_size**2
    cloth, before = None, None
    for factor in reversed(levels):
        floor = _shrink(surface, factor)
        cloth = np.full(floor.shape, floor.min()) if cloth is None else _resample(cloth, floor.shape, before / factor)
        cloth = np.minimum(cloth, floor)
        push = lift * (factor * cell) ** 2
        for _ in range(iterations):
            mean = scipy.ndimage.convolve(cloth, _NEIGHBOURS, mode="nearest")
            moved = np.minimum(mean + push, floor)
            change = np.abs(moved - cloth).max()
            cloth = moved
            if change < 1e-3:
                break
        before = factor
    return _resample(cloth, surface.shape, finest)


def from_cloth(
    dsm_path: str,
    resolution: tuple[float, float] = defaults.DTM.RESOLUTION,
    footprints: gpd.GeoSeries | None = None,
    buffer: float = defaults.DTMFilter.BUILDING_BUFFER,
    cloth_resolution: float = defaults.DTMCloth.CLOTH_RESOLUTION,
    object_size: float = defaults.DTMCloth.OBJECT_SIZE,
    max_sag: float = defaults.DTMCloth.MAX_SAG,
    class_threshold: float = defaults.DTMCloth.CLASS_THRESHOLD,
    iterations: int = defaults.DTMCloth.ITERATIONS,
    max_depression_depth: float | None = defaults.DTM.MAX_DEPRESSION_DEPTH,
    smooth: bool = defaults.DTMFilter.SMOOTH,
    smoothing_sigma: float = defaults.DTMFilter.SMOOTHING_SIGMA,
    nodata: float = defaults.DTM.NODATA,
    area_of_interest: gpd.GeoSeries | None = None,
) -> np.ndarray:
    """DTM from a cloth laid on the upside-down DSM.

    Args:
        dsm_path (str): Path to the DSM raster.
        resolution (tuple[float, float]): ``(x, y)`` output resolution in metres.
        footprints (gpd.GeoSeries | None): Building footprints. Their pixels are never ground.
        buffer (float): Distance (metres) added around every footprint.
        cloth_resolution (float): Spacing of the cloth particles in metres.
        object_size (float): Width (metres) of the objects to bridge.
        max_sag (float): Depth (metres) the cloth enters an object of that width.
        class_threshold (float): Distance (metres) to the cloth still taken as ground.
        iterations (int): Iterations per level, from coarse to fine.
        max_depression_depth (float | None): Closed depressions deeper than this (metres)
            are never ground. ``None`` disables the check.
        smooth (bool): Whether to Gaussian-smooth the DTM.
        smoothing_sigma (float): Gaussian sigma in metres.
        nodata (float): Nodata value of the DSM (auto-resolved if ``None``), also
            written to output pixels without data.
        area_of_interest (gpd.GeoSeries | None): Optional area restricting where the DTM is computed.

    Returns:
        np.ndarray: The DTM on the working grid.
    """
    scene = load_scene(dsm_path, resolution, footprints, buffer, max_depression_depth, nodata, area_of_interest)
    cloth = drape_cloth(scene.surface, scene.cell, cloth_resolution, object_size, max_sag, iterations)
    return dtm_from_ground(scene, scene.surface - cloth <= class_threshold, smooth, smoothing_sigma)
