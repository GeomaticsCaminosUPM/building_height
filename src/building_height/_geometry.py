"""Generic vector/scattered-data helpers used across the terrain and roof modules.

Three unrelated but frequently reused numerical tools live here:

1. **Scattered-point gradient estimation** (:func:`nearest_neighbor_gradient`).
   Given a cloud of points carrying a scalar value (e.g. an elevation sampled
   along a street), the local gradient at each point is estimated as the
   steepest signed slope to any of its ``k`` nearest neighbours within a
   ``min_distance`` radius: ``max_i |value_i - value_j| / distance(i, j)``.
   This is a cheap, robust, non-parametric alternative to fitting a plane
   through the neighbourhood and is used by
   :func:`building_height.dtm.from_streets` to reject seed points sitting on a
   kerb, a ramp, or otherwise not representative of flat, local ground.

2. **Scattered-point interpolation to a raster** (:func:`tin_interpolate`).
   Builds a Delaunay triangulation of the ground-truth points and linearly
   interpolates it onto a regular grid, i.e. a triangulated irregular network
   (TIN) rasterization. This turns the sparse "confirmed ground" samples
   produced by either DTM method into a continuous terrain surface. Linear
   interpolation is only defined *inside* the convex hull of the input
   points, which for method A (streets) can leave large gaps wherever no
   street runs for a few hundred metres; by default (``fill_holes=True``)
   those gaps are filled by nearest-neighbour extrapolation from the same
   points, so ground seeds do not need to blanket the whole area for the DTM
   to cover it -- only within-hull cells get the (more accurate) linear
   estimate, cells outside it get the nearest seed's elevation.

3. **Footprint exclusion buffering** (:func:`exclude_buildings`). Both DTM
   methods must never sample terrain elevation from a pixel that lies inside a
   building footprint or within a configurable safety buffer around it (attics,
   eaves, cast shadows and DSM edge effects all bias pixels near a building
   wall upward). This helper produces the "keep" mask/geometry difference used
   to filter candidate ground samples before they reach either DTM algorithm.
"""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import pandas as pd
from scipy.interpolate import LinearNDInterpolator, NearestNDInterpolator
from scipy.spatial import Delaunay, cKDTree

from ._raster import resolution_to_shape


def nearest_neighbor_gradient(
    points: gpd.GeoDataFrame,
    value_column: str = "height",
    k: int = 10,
    min_distance: float = 50,
) -> list[float]:
    """Estimate a local, signed gradient at each point from its nearest neighbours.

    For every point, the ``k`` nearest neighbours within ``min_distance`` are
    inspected and the steepest signed slope ``(value_i - value_j) / distance``
    is kept as that point's gradient estimate. Points with no neighbour within
    ``min_distance`` get a ``NaN`` gradient. Callers are expected to reject
    points by thresholding the returned gradient (e.g.
    :mod:`building_height.dtm._refine`'s ``max_gradient``) -- this function
    itself never discards a point for having a *high* gradient, only for
    lacking any neighbour to compare against.

    Args:
        points (gpd.GeoDataFrame): Point geometries with a scalar ``value_column``.
        value_column (str): Name of the scalar column to differentiate.
        k (int): Number of nearest neighbours to examine (capped at ``len(points) - 1``).
        min_distance (float): Maximum neighbour distance considered, in CRS units.

    Returns:
        list[float]: Gradients aligned with ``points.index``. Exact duplicate
            ``(geometry, value)`` rows are treated as one sample and share its gradient.
    """
    if k + 1 > len(points):
        k = len(points) - 1
    if k < 1:
        return [np.nan] * len(points)

    orig_index = pd.DataFrame({"index": points.index})
    pts = points[[value_column, "geometry"]].copy()
    pts["index"] = pts.index
    pts = pts.drop_duplicates(["geometry", value_column]).reset_index(drop=True)

    if k + 1 > len(pts):
        k = len(pts) - 1
    if k < 1:
        return [np.nan] * len(points)

    coords = np.column_stack([pts.geometry.x.to_numpy(), pts.geometry.y.to_numpy()])
    values = pts[value_column].to_numpy()

    tree = cKDTree(coords)
    distances, indices = tree.query(coords, k=k + 1)

    height_diffs = values[:, None] - values[indices]
    safe_distances = np.where(distances == 0, 1e-20, distances)
    gradients = height_diffs / safe_distances

    abs_gradients = np.abs(gradients)
    abs_gradients[:, 0] = -np.inf  # ignore self-comparison
    gradients[:, 0] = -np.inf

    out_of_range = distances > min_distance
    abs_gradients[out_of_range] = -np.inf
    gradients[out_of_range] = -np.inf

    has_neighbor = np.any(distances[:, 1:] <= min_distance, axis=1)

    max_grad_idx = np.argmax(abs_gradients, axis=1)
    pts["gradient"] = np.where(has_neighbor, gradients[np.arange(len(pts)), max_grad_idx], np.nan)

    merged = orig_index.merge(pts[["index", "gradient"]], on="index", how="left")
    return list(merged["gradient"])


def tin_interpolate(
    points: gpd.GeoDataFrame,
    bounds: gpd.GeoSeries,
    value_column: str = "height",
    shape: tuple[int, int] | None = None,
    resolution: tuple[float, float] | None = None,
    fill_holes: bool = True,
) -> np.ndarray:
    """Rasterize scattered points onto a regular grid via Delaunay/TIN interpolation.

    Args:
        points (gpd.GeoDataFrame): Point geometries with a scalar ``value_column``.
        bounds (gpd.GeoSeries): Total bounds and CRS define the output raster extent.
        value_column (str): Name of the scalar column to interpolate.
        shape (tuple[int, int] | None): Output ``(width, height)`` in pixels.
            Mutually exclusive with ``resolution``.
        resolution (tuple[float, float] | None): Output ``(x, y)`` ground sampling
            distance; converted to ``shape`` via
            :func:`building_height._raster.resolution_to_shape`.
        fill_holes (bool): If ``True``, cells outside the convex hull of
            ``points`` are filled by nearest-neighbour extrapolation.

    Returns:
        np.ndarray: ``(height, width)`` north-up grid (row 0 = north edge, as
            :func:`building_height._raster.save_raster` writes it); ``NaN`` outside
            the convex hull only if ``fill_holes`` is ``False``.
    """
    points = points.to_crs(bounds.crs)
    if resolution is not None:
        shape = resolution_to_shape(bounds, resolution)

    xy = np.column_stack([points.geometry.x.to_numpy(), points.geometry.y.to_numpy()])
    values = points[value_column].to_numpy()

    tri = Delaunay(xy)
    interpolator = LinearNDInterpolator(tri, values)

    xmin, ymin, xmax, ymax = bounds.total_bounds
    width, height = shape
    # Pixel centres of a north-up raster (row 0 = north edge, column 0 = west
    # edge), the same grid ``rasterio.transform.from_bounds`` / ``save_raster``
    # georeference the result with.
    xs = xmin + (np.arange(width) + 0.5) * (xmax - xmin) / width
    ys = ymax - (np.arange(height) + 0.5) * (ymax - ymin) / height
    grid_x, grid_y = np.meshgrid(xs, ys)
    grid_z = interpolator(grid_x, grid_y)

    if fill_holes:
        missing = np.isnan(grid_z)
        if missing.any():
            nearest = NearestNDInterpolator(xy, values)
            grid_z[missing] = nearest(grid_x[missing], grid_y[missing])

    return grid_z


def bearing_from_vector(dx: np.ndarray | float, dy: np.ndarray | float) -> np.ndarray | float:
    """Convert a projected-CRS ``(dx, dy)`` vector (east, north components) to a compass bearing.

    A bearing is the angle measured clockwise from geographic/grid north, in
    ``[0, 360)`` degrees. Every "direction" reported by this package (roof
    part slope direction, street/surrounding-terrain gradient direction) uses
    this convention, computed on coordinates already reprojected to a metric
    (UTM) CRS so that "north" corresponds to the CRS's ``+y`` axis and "east"
    to its ``+x`` axis.

    Args:
        dx (np.ndarray | float): Eastward component(s) of the vector.
        dy (np.ndarray | float): Northward component(s) of the vector.

    Returns:
        np.ndarray | float: Bearing(s) in degrees, ``0`` = north, ``90`` = east,
            wrapped to ``[0, 360)``.
    """
    return (90.0 - np.degrees(np.arctan2(dy, dx))) % 360.0


def fit_plane_gradient(x: np.ndarray, y: np.ndarray, z: np.ndarray, outlier_sigma: float = 2.0) -> tuple[float, float]:
    """Least-squares plane fit ``z = a*x + b*y + c``, returning the ``(a, b)`` gradient.

    A single robustness pass is applied: after an initial fit, points whose
    residual exceeds ``outlier_sigma`` standard deviations are dropped and the
    plane is refit, so a handful of contaminated pixels (a parked truck on a
    street, a fence, DSM noise) do not dominate the estimated slope.

    Args:
        x (np.ndarray): Point x-coordinates (projected CRS, metres).
        y (np.ndarray): Point y-coordinates (projected CRS, metres).
        z (np.ndarray): Point elevations.
        outlier_sigma (float): Residual standard-deviation threshold for the
            second, robust fitting pass.

    Returns:
        tuple[float, float]: ``(dz/dx, dz/dy)``; ``(nan, nan)`` if fewer than 3
            points are available.
    """
    if len(x) < 3:
        return np.nan, np.nan

    design = np.column_stack([x, y, np.ones_like(x)])
    coeffs, *_ = np.linalg.lstsq(design, z, rcond=None)
    residuals = z - design @ coeffs
    std = np.std(residuals)
    if std > 0:
        keep = np.abs(residuals) <= outlier_sigma * std
        if keep.sum() >= 3 and keep.sum() < len(x):
            design, z = design[keep], z[keep]
            coeffs, *_ = np.linalg.lstsq(design, z, rcond=None)

    return float(coeffs[0]), float(coeffs[1])


def exclude_buildings(
    candidate_area: gpd.GeoSeries,
    footprints: gpd.GeoSeries | None,
    buffer: float = 10.0,
) -> gpd.GeoSeries:
    """Remove building footprints (plus a safety buffer) from candidate ground areas.

    Args:
        candidate_area (gpd.GeoSeries): Areas ground samples may be drawn from
            (e.g. a buffer around a street).
        footprints (gpd.GeoSeries | None): Footprints to exclude, or ``None`` to
            leave ``candidate_area`` untouched.
        buffer (float): Distance (metres) added around every footprint before
            subtracting it, to avoid eaves, shadows and DSM edge effects.

    Returns:
        gpd.GeoSeries: ``candidate_area`` minus the buffered footprints, in
            ``candidate_area``'s CRS.
    """
    if footprints is None or len(footprints) == 0:
        return candidate_area
    exclusion = footprints.to_crs(candidate_area.crs).buffer(buffer).union_all()
    return candidate_area.difference(exclusion)
