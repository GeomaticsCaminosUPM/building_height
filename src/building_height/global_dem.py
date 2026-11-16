"""Download crops of free global elevation models.

Sources (all ~30 m, EGM2008 heights, no sign-up; only the requested window
is streamed via GDAL range requests, then cached):

- ``"fabdem"`` (default): FABDEM V1-2, bare earth (buildings/forest
  removed). CC BY-NC-SA 4.0 (non-commercial).
- ``"gedtm30"``: GEDTM30 v1.2 (OpenGeoHub), bare earth. CC BY 4.0.
- ``"copernicus"``: Copernicus GLO-30, a surface model (partly includes
  buildings/canopy). Free, commercial use allowed.

No free global bare-earth DTM finer than 30 m exists. On Ensanche Quisqueya
FABDEM gave the best building heights of the three.
"""

from __future__ import annotations

import math
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import geopandas as gpd
import rasterio
import rasterio.merge

__all__ = ["SOURCES", "GlobalDEMSource", "download", "tiles_covering"]


@dataclass(frozen=True)
class GlobalDEMSource:
    """Description of a supported global elevation model.

    Attributes:
        name (str): Source key in :data:`SOURCES`.
        description (str): Human-readable description.
        bare_earth (bool): ``True`` for a true terrain model (buildings/vegetation removed).
        vertical_datum (str): Vertical datum of the heights.
        resolution_m (float): Native resolution in metres.
        licence (str): Licence summary.
        url_for_tile (Callable[[int, int], str]): ``(lat, lon)`` of a 1x1 degree
            tile's south-west corner -> GDAL dataset name.
    """

    name: str
    description: str
    bare_earth: bool
    vertical_datum: str
    resolution_m: float
    licence: str
    url_for_tile: Callable[[int, int], str]


def _hemisphere(lat: int, lon: int, lat_digits: int = 2, lon_digits: int = 3) -> str:
    """Tile name prefix such as ``N18W070``.

    Args:
        lat (int): Tile south-west corner latitude.
        lon (int): Tile south-west corner longitude.
        lat_digits (int): Zero-padded width of the latitude.
        lon_digits (int): Zero-padded width of the longitude.

    Returns:
        str: The hemisphere-prefixed tile name.
    """
    ns = "N" if lat >= 0 else "S"
    ew = "E" if lon >= 0 else "W"
    return f"{ns}{abs(lat):0{lat_digits}d}{ew}{abs(lon):0{lon_digits}d}"


def _fabdem_url(lat: int, lon: int) -> str:
    """GDAL dataset name of a FABDEM tile.

    Args:
        lat (int): Tile south-west corner latitude.
        lon (int): Tile south-west corner longitude.

    Returns:
        str: The ``/vsizip//vsicurl/`` path.
    """
    # Tiles are grouped into 10x10 degree archives named after the archive's
    # south-west and north-east corners, e.g. N10W070-N20W060_FABDEM_V1-2.zip
    # holds N18W070_FABDEM_V1-2.tif.
    lat0, lon0 = 10 * math.floor(lat / 10), 10 * math.floor(lon / 10)
    archive = f"{_hemisphere(lat0, lon0)}-{_hemisphere(lat0 + 10, lon0 + 10)}_FABDEM_V1-2.zip"
    tile = f"{_hemisphere(lat, lon)}_FABDEM_V1-2.tif"
    return f"/vsizip//vsicurl/https://data.bris.ac.uk/datasets/s5hqmjcdj8yo2ibzi9b4ew3sn/{archive}/{tile}"


def _copernicus_url(lat: int, lon: int) -> str:
    """GDAL dataset name of a Copernicus GLO-30 tile.

    Args:
        lat (int): Tile south-west corner latitude.
        lon (int): Tile south-west corner longitude.

    Returns:
        str: The ``/vsicurl/`` path.
    """
    ns = "N" if lat >= 0 else "S"
    ew = "E" if lon >= 0 else "W"
    name = f"Copernicus_DSM_COG_10_{ns}{abs(lat):02d}_00_{ew}{abs(lon):03d}_00_DEM"
    return f"/vsicurl/https://copernicus-dem-30m.s3.amazonaws.com/{name}/{name}.tif"


def _gedtm30_url(lat: int, lon: int) -> str:
    """GDAL dataset name of the (single, global) GEDTM30 raster.

    Args:
        lat (int): Tile south-west corner latitude.
        lon (int): Tile south-west corner longitude.

    Returns:
        str: The ``/vsicurl/`` path.
    """
    # A single global Cloud Optimized GeoTIFF (no tiling).
    return "/vsicurl/https://s3.opengeohub.org/global/dtm/v1.2/gedtm_rf_m_30m_s_20060101_20151231_go_epsg.4326.3855_v1.2.tif"


SOURCES: dict[str, GlobalDEMSource] = {
    "gedtm30": GlobalDEMSource(
        name="gedtm30",
        description="GEDTM30 v1.2 (OpenGeoHub): global ensemble machine-learning bare-earth DTM.",
        bare_earth=True,
        vertical_datum="EGM2008",
        resolution_m=30.0,
        licence="CC BY 4.0 (free, including commercial use)",
        url_for_tile=_gedtm30_url,
    ),
    "fabdem": GlobalDEMSource(
        name="fabdem",
        description="FABDEM V1-2: Copernicus GLO-30 with buildings and forests removed (bare earth).",
        bare_earth=True,
        vertical_datum="EGM2008",
        resolution_m=30.0,
        licence="CC BY-NC-SA 4.0 (non-commercial)",
        url_for_tile=_fabdem_url,
    ),
    "copernicus": GlobalDEMSource(
        name="copernicus",
        description="Copernicus DEM GLO-30 (surface model; partially includes buildings/canopy).",
        bare_earth=False,
        vertical_datum="EGM2008",
        resolution_m=30.0,
        licence="Copernicus DEM licence (free, including commercial use)",
        url_for_tile=_copernicus_url,
    ),
}


def tiles_covering(bounds: tuple[float, float, float, float]) -> list[tuple[int, int]]:
    """1x1 degree tiles (south-west corner ``(lat, lon)``) covering lon/lat ``bounds``.

    Args:
        bounds (tuple[float, float, float, float]): ``(minlon, minlat, maxlon, maxlat)`` in EPSG:4326.

    Returns:
        list[tuple[int, int]]: List of ``(lat, lon)`` integer tile corners.
    """
    minlon, minlat, maxlon, maxlat = bounds
    return [
        (lat, lon)
        for lat in range(math.floor(minlat), math.floor(maxlat) + 1)
        for lon in range(math.floor(minlon), math.floor(maxlon) + 1)
    ]


def _lonlat_bounds(area) -> tuple[float, float, float, float]:
    """Lon/lat bounds of a geometry, raster path or bounds tuple.

    Args:
        area (gpd.GeoSeries | gpd.GeoDataFrame | str | Path | tuple): Area to bound.

    Returns:
        tuple[float, float, float, float]: ``(minlon, minlat, maxlon, maxlat)``.

    Raises:
        TypeError: If ``area`` has an unsupported type.
    """
    if isinstance(area, (gpd.GeoSeries, gpd.GeoDataFrame)):
        return tuple(area.to_crs(4326).total_bounds)
    if isinstance(area, (str, Path)):
        from ._raster import raster_bounds

        return tuple(raster_bounds(str(area), crs=4326).total_bounds)
    if len(area) == 4:
        return tuple(float(v) for v in area)
    raise TypeError("area must be a GeoSeries/GeoDataFrame, a raster path, or (minlon, minlat, maxlon, maxlat).")


def download(
    area,
    source: str = "fabdem",
    cache_dir: str | Path | None = None,
    margin: float = 0.005,
) -> Path:
    """Download (and cache) a crop of a global elevation model covering ``area``.

    Only the pixels inside the requested window are transferred (HTTP range
    requests through GDAL), mosaicking several 1x1 degree tiles if the area
    straddles a tile edge.

    Args:
        area (gpd.GeoSeries | gpd.GeoDataFrame | str | Path | tuple): What to
            cover: geometries (any CRS), a raster path, or lon/lat bounds
            ``(minlon, minlat, maxlon, maxlat)``.
        source (str): Key of :data:`SOURCES` (``"fabdem"``, ``"gedtm30"`` or ``"copernicus"``).
        cache_dir (str | Path | None): Directory for the cached crop; defaults to a
            ``building_height_global_dem`` folder in the system temp directory.
        margin (float): Padding (degrees) added on every side of ``area``.

    Returns:
        Path: Path to a GeoTIFF in EPSG:4326 at the source's native resolution,
            float32, nodata ``-9999``, heights in the source's vertical datum.

    Raises:
        ValueError: If ``source`` is unknown.
        RuntimeError: If no tile could be read for the area (no coverage, or
            the server is unreachable).
    """
    if source not in SOURCES:
        raise ValueError(f"Unknown global DEM source {source!r}; choose one of {sorted(SOURCES)}.")
    spec = SOURCES[source]

    minlon, minlat, maxlon, maxlat = _lonlat_bounds(area)
    minlon, minlat, maxlon, maxlat = minlon - margin, minlat - margin, maxlon + margin, maxlat + margin

    cache_dir = Path(cache_dir) if cache_dir is not None else Path(tempfile.gettempdir()) / "building_height_global_dem"
    cache_dir.mkdir(parents=True, exist_ok=True)
    name = f"{source}_{minlon:.4f}_{minlat:.4f}_{maxlon:.4f}_{maxlat:.4f}.tif".replace("-", "m")
    destination = cache_dir / name
    if destination.exists():
        return destination

    with rasterio.Env(GDAL_HTTP_MAX_RETRY=3, GDAL_HTTP_RETRY_DELAY=2, GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"):
        datasets = []
        try:
            urls = dict.fromkeys(spec.url_for_tile(lat, lon) for lat, lon in tiles_covering((minlon, minlat, maxlon, maxlat)))
            for url in urls:
                try:
                    datasets.append(rasterio.open(url))
                except rasterio.errors.RasterioIOError:
                    continue  # tile not published (ocean, withheld) or unreachable
            if not datasets:
                raise RuntimeError(f"No {source} tile could be read for bounds {(minlon, minlat, maxlon, maxlat)}.")
            mosaic, transform = rasterio.merge.merge(
                datasets, bounds=(minlon, minlat, maxlon, maxlat), nodata=-9999.0, dtype="float32"
            )
            crs = datasets[0].crs
        finally:
            for dataset in datasets:
                dataset.close()

    profile = {
        "driver": "GTiff", "dtype": "float32", "count": 1, "crs": crs, "transform": transform,
        "width": mosaic.shape[2], "height": mosaic.shape[1], "nodata": -9999.0, "compress": "deflate",
    }
    tmp = destination.with_suffix(".part.tif")
    with rasterio.open(tmp, "w", **profile) as dst:
        dst.write(mosaic.astype("float32"))
        dst.update_tags(source=spec.description, vertical_datum=spec.vertical_datum, licence=spec.licence)
    tmp.replace(destination)
    return destination
