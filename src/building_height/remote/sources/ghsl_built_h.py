"""GHS-BUILT-H (JRC Global Human Settlement Layer, building height) access.

GHS-BUILT-H R2023A gives, per grid cell, a 2018-epoch building height
estimate derived from AW3D30, SRTM30 and a Sentinel-2 composite. Two
variants exist: ANBH (Average Net Building Height, height averaged over
the built-up area only, i.e. representative of the buildings themselves)
and AGBH (Average Gross Building Height, averaged over the whole cell
including open space, so it dilutes toward zero in low-density areas).
ANBH is what this module uses, since it is the one comparable to an
actual per-building height, not a settlement density proxy.

Published as a single 5.5GB global WGS84 mosaic, or as a tiles/
directory of per-10x10-degree tiles (a few MB to under 100MB each,
this module always uses these). The tile grid is not documented in a
form this module could just read off a page: verified empirically by
downloading one tile and checking its real bounds against its
filename's row/column, which is where the formulas below come from,
not guessed.

Grid: 3 arc-second (0.0008333 deg) pixels, 12000x12000 pixels per tile,
i.e. each tile is exactly 10x10 degrees. Column index increases eastward
from lon=-180 (col=1), row index increases southward from lat=90 (row=1):

    col = floor((lon + 180) / 10) + 1
    row = floor((90 - lat) / 10) + 1

Confirmed against two real tiles: R4_C19 covers lon [0, 10), lat
[49, 59) (Western Europe), R8_C12 covers lon [-70, -60), lat [9, 19)
(the Caribbean, including Santo Domingo).
"""

from __future__ import annotations

import math
import zipfile
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
import requests
from shapely.geometry.base import BaseGeometry

from building_height.remote._retry import request_with_retry

TILE_ZIP_URL_TEMPLATE = (
    "https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/GHSL/GHS_BUILT_H_GLOBE_R2023A/"
    "GHS_BUILT_H_ANBH_E2018_GLOBE_R2023A_4326_3ss/V1-0/tiles/"
    "GHS_BUILT_H_ANBH_E2018_GLOBE_R2023A_4326_3ss_V1_0_R{row}_C{col}.zip"
)
TILE_INNER_TIF_TEMPLATE = "GHS_BUILT_H_ANBH_E2018_GLOBE_R2023A_4326_3ss_V1_0_R{row}_C{col}.tif"

# A cell with less than this many meters of net building height is
# treated as "no building here" (bare ground / vegetation / water),
# not a real near-zero building, matching the product's own documented
# behaviour of reporting ~0 for unbuilt cells.
MIN_PLAUSIBLE_HEIGHT_M = 1.0
MAX_PLAUSIBLE_HEIGHT_M = 300.0


def _tile_for_point(lat: float, lon: float) -> tuple[int, int]:
    col = math.floor((lon + 180) / 10) + 1
    row = math.floor((90 - lat) / 10) + 1
    return row, col


def _tiles_covering_bounds(geometry_wgs84: BaseGeometry) -> list[tuple[int, int]]:
    minx, miny, maxx, maxy = geometry_wgs84.bounds
    corners = [(minx, miny), (minx, maxy), (maxx, miny), (maxx, maxy)]
    return sorted({_tile_for_point(lat, lon) for lon, lat in corners})


def _download_tile(row: int, col: int, cache_dir: Path) -> Path | None:
    inner_name = TILE_INNER_TIF_TEMPLATE.format(row=row, col=col)
    extracted_path = cache_dir / inner_name
    if extracted_path.exists():
        return extracted_path

    url = TILE_ZIP_URL_TEMPLATE.format(row=row, col=col)
    resp = request_with_retry(
        lambda: requests.get(url, timeout=180),
        description=f"GHS-BUILT-H tile R{row}_C{col}",
        ignore_status_codes=frozenset({404}),
    )
    if resp.status_code == 404:
        # An all-ocean/all-empty tile is not published, real and expected.
        return None

    cache_dir.mkdir(parents=True, exist_ok=True)
    zip_path = cache_dir / f"R{row}_C{col}.zip"
    zip_path.write_bytes(resp.content)
    with zipfile.ZipFile(zip_path) as zf:
        zf.extract(inner_name, cache_dir)
    zip_path.unlink()
    return extracted_path


def sample_ghsl_height(
    footprints: gpd.GeoDataFrame, cache_dir: Path
) -> pd.Series:
    """Samples GHS-BUILT-H ANBH at each footprint's representative point.

    Args:
        footprints: GeoDataFrame with an "id" column and polygon geometry
            in EPSG:4326.
        cache_dir: where downloaded tiles are cached, gitignored.

    Returns:
        A pandas Series indexed like footprints["id"], with the sampled
        height in meters, or NaN where no tile covers the point or the
        value falls outside the plausible range.
    """
    aoi = footprints.geometry.union_all()
    tiles = _tiles_covering_bounds(aoi)

    tile_paths = []
    for row, col in tiles:
        path = _download_tile(row, col, cache_dir)
        if path is not None:
            tile_paths.append(path)

    if not tile_paths:
        return pd.Series(np.nan, index=footprints["id"], name="height_ghsl")

    # Representative point: centroid if inside the polygon (true for the
    # vast majority of real building footprints, including non-convex
    # ones as long as they're not extremely concave), point_on_surface
    # otherwise, same fallback building_year uses for exactly this
    # reason (rasters/sampling.py's _representative_points).
    centroids = footprints.geometry.centroid
    outside = ~centroids.within(footprints.geometry)
    points = centroids.copy()
    if outside.any():
        points.loc[outside] = footprints.geometry[outside].representative_point()

    values = _sample_points_across_tiles(points, tile_paths)
    values.index = footprints["id"]
    values.name = "height_ghsl"

    implausible = (values < MIN_PLAUSIBLE_HEIGHT_M) | (values > MAX_PLAUSIBLE_HEIGHT_M)
    values[implausible] = np.nan
    return values


def _sample_points_across_tiles(points: gpd.GeoSeries, tile_paths: list[Path]) -> pd.Series:
    """Samples a whole set of points against a small set of raster tiles
    using rasterio's own batched sample() (implemented in C), instead of
    a Python loop doing one .index() + windowed read per building. For
    each tile, only the points whose coordinates actually fall inside
    that tile's bounds are sent to sample(), found with a single
    vectorized numpy comparison across all points at once rather than a
    per-point Python check.

    First-tile-wins for a point covered by more than one tile (the same
    behaviour the original per-point loop had), and this only matters at
    a tile boundary, where adjacent tiles' values are essentially
    identical anyway.
    """
    xs = points.x.to_numpy()
    ys = points.y.to_numpy()
    values = np.full(len(points), np.nan)
    resolved = np.zeros(len(points), dtype=bool)

    for path in tile_paths:
        with rasterio.open(path) as src:
            b = src.bounds
            in_bounds = (~resolved) & (xs >= b.left) & (xs <= b.right) & (ys >= b.bottom) & (ys <= b.top)
            if not in_bounds.any():
                continue
            idx = np.nonzero(in_bounds)[0]
            coords = list(zip(xs[idx], ys[idx]))
            sampled = np.array([v[0] for v in src.sample(coords)], dtype=float)
            if src.nodata is not None:
                sampled[sampled == src.nodata] = np.nan
            values[idx] = sampled
            resolved[idx] = True

    return pd.Series(values, dtype=float)
