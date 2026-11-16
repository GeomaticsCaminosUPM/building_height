"""Right-angle / straight-edge regularization of pixel-derived polygons.

Polygons vectorized from a raster mask (:func:`rasterio.features.shapes`)
inherit the raster's staircase pixel boundary: a perfectly straight,
perfectly orthogonal real-world roof edge comes out as a jagged zig-zag of
1-pixel steps. Left as-is, that noise dominates any downstream shape metric
(area, perimeter, direction). :func:`regularize` removes it in two stages:

1. **Douglas-Peucker simplification** (``shapely.Polygon.simplify``) collapses
   the staircase into a small number of near-diagonal segments.
2. **Orthogonal snapping**: the polygon's dominant edge direction is
   estimated as the length-weighted circular mean of every edge's bearing,
   folded into a 0-90 degree range (so that edges running "north-south" and
   "east-west" both contribute to the same estimate of the building's
   rectilinear grid, per the common assumption that building edges are either
   parallel or perpendicular to one dominant direction). Every edge is then
   snapped to whichever of the two orthogonal directions it is closest to,
   and the polygon is rebuilt by intersecting consecutive snapped infinite
   lines -- the same construction used by manual "square-up" digitizing: each
   original vertex is replaced by the intersection of its two adjacent,
   angle-snapped edges.

This is a heuristic, not an exact reconstruction: buildings with genuinely
non-orthogonal walls (e.g. a 45-degree-cut corner, a circular bay) will be
over-regularized. It is intentionally aimed at removing pixel-grid noise from
roof-part boundaries, where the assumption of an approximately rectilinear
building footprint is usually reasonable.
"""

from __future__ import annotations

import numpy as np
import shapely
from shapely.geometry import Polygon


def _principal_direction(coords: list[tuple[float, float]]) -> float:
    """Length-weighted circular mean edge bearing, folded to a [0, pi/2) range.

    Args:
        coords (list[tuple[float, float]]): Closed ring coordinates.

    Returns:
        float: Dominant edge angle in radians, in ``[0, pi/2)``.
    """
    coords = np.asarray(coords)
    seg = np.diff(coords, axis=0)
    lengths = np.hypot(seg[:, 0], seg[:, 1])
    valid = lengths > 1e-9
    if not valid.any():
        return 0.0
    angles = np.arctan2(seg[valid, 1], seg[valid, 0])
    lengths = lengths[valid]
    theta = angles * 4  # 4x trick: makes directions 90 degrees apart coincide
    mean_sin = np.sum(lengths * np.sin(theta))
    mean_cos = np.sum(lengths * np.cos(theta))
    if mean_sin == 0 and mean_cos == 0:
        return 0.0
    return (np.arctan2(mean_sin, mean_cos) / 4) % (np.pi / 2)


def _snap_edges(coords: list[tuple[float, float]], principal: float) -> list[tuple[float, float, float]]:
    """Snap every edge to the closest of the two orthogonal principal directions.

    Args:
        coords (list[tuple[float, float]]): Closed ring coordinates.
        principal (float): Dominant edge angle in radians.

    Returns:
        list[tuple[float, float, float]]: One ``(mid_x, mid_y, snapped_angle)``
            per non-degenerate edge.
    """
    a0 = principal % np.pi
    a1 = (principal + np.pi / 2) % np.pi
    lines = []
    n = len(coords) - 1
    for i in range(n):
        (x1, y1), (x2, y2) = coords[i], coords[i + 1]
        length = np.hypot(x2 - x1, y2 - y1)
        if length < 1e-9:
            continue
        edge_angle = np.arctan2(y2 - y1, x2 - x1) % np.pi
        d0 = min(abs(edge_angle - a0), np.pi - abs(edge_angle - a0))
        d1 = min(abs(edge_angle - a1), np.pi - abs(edge_angle - a1))
        snapped = a0 if d0 <= d1 else a1
        lines.append(((x1 + x2) / 2, (y1 + y2) / 2, snapped))
    return lines


def _line_intersection(l1: tuple[float, float, float], l2: tuple[float, float, float]) -> tuple[float, float] | None:
    """Intersect two infinite lines given as ``(x, y, angle)``.

    Args:
        l1 (tuple[float, float, float]): First line ``(x, y, angle)``.
        l2 (tuple[float, float, float]): Second line ``(x, y, angle)``.

    Returns:
        tuple[float, float] | None: Intersection point, or ``None`` if parallel.
    """
    x1, y1, a1 = l1
    x2, y2, a2 = l2
    d1 = np.array([np.cos(a1), np.sin(a1)])
    d2 = np.array([np.cos(a2), np.sin(a2)])
    matrix = np.column_stack([d1, -d2])
    rhs = np.array([x2 - x1, y2 - y1])
    det = np.linalg.det(matrix)
    if abs(det) < 1e-9:
        return None
    t = np.linalg.solve(matrix, rhs)
    return (x1 + t[0] * d1[0], y1 + t[0] * d1[1])


def regularize(polygon: Polygon, simplify_tolerance: float) -> Polygon:
    """Simplify a pixel-derived polygon and snap its edges to a dominant right-angle grid.

    Args:
        polygon (Polygon): Input polygon, typically vectorized from a raster mask.
        simplify_tolerance (float): Douglas-Peucker tolerance (CRS units,
            usually the pixel size) applied before angle snapping.

    Returns:
        Polygon: The regularized polygon, or the (simplified) input if
            regularization is not well-posed.
    """
    simplified = polygon.simplify(simplify_tolerance, preserve_topology=True)
    if simplified.is_empty or not isinstance(simplified, Polygon):
        return polygon
    coords = list(simplified.exterior.coords)
    if len(coords) < 4:
        return simplified

    principal = _principal_direction(coords)
    lines = _snap_edges(coords, principal)
    if len(lines) < 3:
        return simplified

    new_coords = []
    for i in range(len(lines)):
        pt = _line_intersection(lines[i - 1], lines[i])
        if pt is None:
            pt = (lines[i][0], lines[i][1])
        new_coords.append(pt)
    new_coords.append(new_coords[0])

    try:
        rebuilt = Polygon(new_coords)
        if not rebuilt.is_valid or rebuilt.area <= 0:
            rebuilt = shapely.make_valid(rebuilt)
        if rebuilt.geom_type != "Polygon" or rebuilt.area <= 0:
            return simplified
        return rebuilt
    except Exception:
        return simplified
