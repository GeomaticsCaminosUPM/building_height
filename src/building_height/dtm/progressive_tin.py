"""Progressive TIN densification (Axelsson, 2000).

The lowest point of every cell of a coarse grid is ground. The points are
joined in triangles. A new point is ground when it is close to the plane of
its triangle and seen under a small angle from the three corners. The
triangles are rebuilt with the new points until few are added.
"""

from __future__ import annotations

import geopandas as gpd
import numpy as np
from scipy.spatial import Delaunay

from .. import defaults
from ._ground import dtm_from_ground, load_scene


def _lowest_per_block(surface: np.ndarray, usable: np.ndarray, size: int) -> np.ndarray:
    """Row and column of the lowest usable pixel of every block of ``size`` pixels."""
    rows, cols = np.nonzero(usable)
    block = (rows // size) * (surface.shape[1] // size + 1) + cols // size
    order = np.lexsort((surface[rows, cols], block))
    first = np.unique(block[order], return_index=True)[1]
    return np.column_stack((rows, cols))[order[first]]


def _corners(shape: tuple[int, int], points: np.ndarray, heights: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Points just outside the four corners of the grid with the height of their nearest point."""
    rows, cols = shape
    corners = np.array([[-1.0, -1.0], [-1.0, cols], [rows, -1.0], [rows, cols]])
    nearest = ((points[None] - corners[:, None]) ** 2).sum(axis=2).argmin(axis=1)
    return corners, heights[nearest]


def _accepted(
    triangles: Delaunay, corner_heights: np.ndarray, points: np.ndarray, heights: np.ndarray, cell: float,
    max_distance: float, max_angle: float,
) -> np.ndarray:
    """Which candidates fit the triangle they fall in."""
    facet = triangles.find_simplex(points)
    inside = np.nonzero(facet >= 0)[0]
    vertices = triangles.simplices[facet[inside]]
    corners = np.dstack((triangles.points[vertices] * cell, corner_heights[vertices]))
    point = np.column_stack((points[inside] * cell, heights[inside]))
    normal = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    normal /= np.linalg.norm(normal, axis=1, keepdims=True)
    distance = np.abs(np.einsum("ij,ij->i", point - corners[:, 0], normal))
    to_corner = np.linalg.norm(corners - point[:, None], axis=2)
    with np.errstate(divide="ignore", invalid="ignore"):
        angle = np.degrees(np.arcsin(np.clip(distance[:, None] / to_corner, 0, 1))).max(axis=1)
    fits = np.zeros(len(points), dtype=bool)
    fits[inside] = (distance <= max_distance) & (np.nan_to_num(angle, nan=0.0) <= max_angle)
    return fits


def progressive_tin_ground(
    surface: np.ndarray, usable: np.ndarray, cell: float, seed_spacing: float, point_spacing: float,
    max_distance: float, max_angle: float, max_iterations: int,
) -> np.ndarray:
    """Ground pixels of a surface by progressive TIN densification.

    Args:
        surface (np.ndarray): 2-D elevation without gaps.
        usable (np.ndarray): Pixels that may be ground.
        cell (float): Pixel size in metres.
        seed_spacing (float): Side (metres) of the cells that give one seed each.
        point_spacing (float): Spacing (metres) of the candidates.
        max_distance (float): Largest distance (metres) to the plane of the triangle.
        max_angle (float): Largest angle (degrees) seen from its corners.
        max_iterations (int): Most rounds of densification.

    Returns:
        np.ndarray: Boolean mask, true at the accepted points only.
    """
    seeds = _lowest_per_block(surface, usable, max(1, int(round(seed_spacing / cell))))
    candidates = _lowest_per_block(surface, usable, max(1, int(round(point_spacing / cell))))
    ground = np.zeros(surface.shape, dtype=bool)
    ground[tuple(seeds.T)] = True
    corners, corner_heights = _corners(surface.shape, seeds.astype(float), surface[tuple(seeds.T)])
    for _ in range(max_iterations):
        candidates = candidates[~ground[tuple(candidates.T)]]
        known = np.argwhere(ground)
        triangles = Delaunay(np.vstack((known, corners)))
        heights = np.concatenate((surface[ground], corner_heights))
        fits = _accepted(
            triangles, heights, candidates.astype(float), surface[tuple(candidates.T)], cell, max_distance, max_angle
        )
        ground[tuple(candidates[fits].T)] = True
        if fits.sum() <= 0.002 * ground.sum():
            break
    return ground


def from_progressive_tin(
    dsm_path: str,
    resolution: tuple[float, float] = defaults.DTM.RESOLUTION,
    footprints: gpd.GeoSeries | None = None,
    buffer: float = defaults.DTMFilter.BUILDING_BUFFER,
    seed_spacing: float = defaults.DTMProgressiveTIN.SEED_SPACING,
    point_spacing: float = defaults.DTMProgressiveTIN.POINT_SPACING,
    max_distance: float = defaults.DTMProgressiveTIN.MAX_DISTANCE,
    max_angle: float = defaults.DTMProgressiveTIN.MAX_ANGLE,
    max_iterations: int = defaults.DTMProgressiveTIN.MAX_ITERATIONS,
    max_depression_depth: float | None = defaults.DTM.MAX_DEPRESSION_DEPTH,
    smooth: bool = defaults.DTMFilter.SMOOTH,
    smoothing_sigma: float = defaults.DTMFilter.SMOOTHING_SIGMA,
    nodata: float = defaults.DTM.NODATA,
    area_of_interest: gpd.GeoSeries | None = None,
) -> np.ndarray:
    """DTM by progressive TIN densification.

    Args:
        dsm_path (str): Path to the DSM raster.
        resolution (tuple[float, float]): ``(x, y)`` output resolution in metres.
        footprints (gpd.GeoSeries | None): Building footprints. Their pixels are never ground.
        buffer (float): Distance (metres) added around every footprint.
        seed_spacing (float): Side (metres) of the cells that give one seed each, wider
            than the objects to remove.
        point_spacing (float): Spacing (metres) of the candidate points.
        max_distance (float): Largest distance (metres) to the plane of the triangle.
        max_angle (float): Largest angle (degrees) seen from its corners.
        max_iterations (int): Most rounds of densification.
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
    ground = progressive_tin_ground(
        scene.surface, scene.usable, scene.cell, seed_spacing, point_spacing, max_distance, max_angle, max_iterations
    )
    return dtm_from_ground(scene, ground, smooth, smoothing_sigma)
