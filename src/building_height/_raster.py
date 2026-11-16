"""Low-level raster I/O helpers shared by every module in this package.

This module has no domain knowledge about terrain, buildings or roofs: it only
knows how to move data between GeoTIFF rasters (read through ``rasterio``) and
vector geometries (``geopandas``/``shapely``), and how to keep track of the
coordinate reference system (CRS) while doing so.

Sampling raster values inside a polygon
----------------------------------------
The workhorse function :func:`sample_raster` masks a raster with a vector
geometry (``rasterio.mask.mask``) and returns the resulting pixel window as a
``(bands, rows, cols)`` array, optionally reduced by a user supplied
``function`` (e.g. a robust statistic). This is the mechanism every
statistical routine in :mod:`building_height.dtm`, :mod:`building_height.height`
and :mod:`building_height.roof_parts` relies on to pull DSM/DTM pixels out of
building footprints, footprint buffers, street buffers, etc.

Resampling to a target resolution
----------------------------------
Because a DSM tile is frequently provided at native sensor resolution (which
may be sub-metric and therefore very heavy to process at full scale), most
functions accept a ``resolution`` argument (in raster CRS units, typically
metres) rather than a raw pixel ``shape``. :func:`resolution_to_shape` converts
the desired ground sampling distance into an output raster shape by dividing
the projected bounding box extent by the resolution, and :func:`sample_raster`
resamples (bilinear) on the fly through an in-memory GDAL dataset before
masking, so all downstream statistics operate on a consistent pixel grid
regardless of the source raster's native resolution.

CRS handling
------------
:func:`get_crs` and :func:`raster_bounds` centralise CRS lookups and defend
against a known GDAL/rasterio edge case where certain custom projections
(e.g. ETRS89-extended / LAEA Europe encoded as a ``LOCAL_CS`` WKT) fail to
round-trip through PROJ; such known cases are remapped to their standard EPSG
code so that reprojections elsewhere in the package do not silently fail.
"""

from __future__ import annotations

import re
import warnings
from typing import Callable

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio as rio
import rasterio.mask
import shapely
from pyproj import CRS


def validate_crs(src: "rio.io.DatasetReader | rio.io.DatasetWriter | dict | CRS | str | int") -> int | CRS:
    """Resolve and sanity-check the CRS of an open raster (or CRS-like object).

    Works around a GDAL/rasterio quirk where some WKT definitions serialize as
    ``LOCAL_CS`` and fail to produce a valid PROJ string. Known offending
    definitions (currently: ETRS89-extended / LAEA Europe) are remapped to
    their standard EPSG code.

    Args:
        src (rio.io.DatasetReader | rio.io.DatasetWriter | dict | CRS | str | int):
            Open dataset, profile dict, ``pyproj.CRS``, EPSG code, CRS string,
            or anything with a ``.crs`` attribute.

    Returns:
        int | CRS: The EPSG code when resolvable, otherwise the ``pyproj.CRS``.

    Raises:
        ValueError: If the CRS is a ``LOCAL_CS`` definition that is not in the
            known remapping table.
        Exception: If ``src`` has no usable CRS information.
    """
    if isinstance(src, dict):
        crs = src["crs"]
    elif isinstance(src, CRS):
        crs = src
    elif isinstance(src, str):
        crs = CRS.from_string(src)
    elif isinstance(src, int):
        crs = CRS.from_epsg(src)
    else:
        try:
            crs = CRS(src.crs)
        except Exception as exc:
            raise Exception(f"src type {type(src)} not accepted: {src}") from exc

    warnings.filterwarnings(
        "ignore",
        message=re.escape(
            "You will likely lose important projection information when "
            "converting to a PROJ string from another format. See: "
            "https://proj.org/faq.html#what-is-the-best-format-for-describing-coordinate-reference-systems"
        ),
        category=UserWarning,
    )

    if len(crs.to_proj4()) == 0:
        crs_str = crs.to_wkt()
        if "LOCAL_CS" in crs_str:
            if "ETRS89-extended / LAEA Europe" in crs_str:
                crs = CRS.from_epsg(3035)
                if isinstance(src, rio.io.DatasetReader) and src.mode != "r":
                    src.crs = crs
                return crs
            raise ValueError("Unknown LOCAL_CS definition; manual intervention needed.")
        raise ValueError("CRS is invalid, but not due to LOCAL_CS.")

    return crs.to_epsg()


def get_crs(file: str) -> int | CRS:
    """Return the (validated) CRS of a raster file.

    Args:
        file (str): Path to a raster file readable by rasterio.

    Returns:
        int | CRS: EPSG code or ``pyproj.CRS`` of the raster, see :func:`validate_crs`.
    """
    try:
        src = rio.open(file, "r+")
    except Exception:
        src = rio.open(file, "r")
    try:
        return validate_crs(src)
    finally:
        src.close()


def raster_bounds(file: str, crs=None) -> gpd.GeoSeries:
    """Return the rectangular footprint of a raster as a one-element GeoSeries.

    Args:
        file (str): Path to a raster file.
        crs (Any): Optional target CRS to reproject the bounding box to.

    Returns:
        gpd.GeoSeries: One polygon (the raster extent) in the raster's CRS, or
            in ``crs`` if given.
    """
    try:
        src = rio.open(file, "r+")
    except Exception:
        src = rio.open(file, "r")
    try:
        file_crs = CRS.from_epsg(get_crs(file))
        box = shapely.geometry.box(src.bounds.left, src.bounds.bottom, src.bounds.right, src.bounds.top)
    finally:
        src.close()

    result = gpd.GeoSeries([box], crs=file_crs)
    if crs is not None:
        result = result.to_crs(crs)
    return result


def projected_bounds(dsm_path: str, area_of_interest: gpd.GeoSeries | None = None) -> gpd.GeoSeries:
    """Area of interest for a raster, guaranteed to be in a projected (metric) CRS.

    Many DSM/DTM products are distributed in a geographic CRS (e.g. EPSG:4326),
    where coordinate differences are degrees, not metres. Every buffer/gradient/
    distance computation in this package assumes metres, so any area of
    interest is reprojected to its estimated UTM zone here before being used
    as the working extent -- the DSM itself is still read/sampled in its own
    native CRS (:func:`sample_raster` reprojects geometries per-call).

    Args:
        dsm_path (str): Path to the DSM raster.
        area_of_interest (gpd.GeoSeries | None): Optional area restricting the
            extent; defaults to the DSM's own bounds.

    Returns:
        gpd.GeoSeries: One-element series in a projected CRS.
    """
    bounds = raster_bounds(dsm_path) if area_of_interest is None else area_of_interest.to_crs(get_crs(dsm_path))
    if not bounds.crs.is_projected:
        bounds = bounds.to_crs(bounds.estimate_utm_crs())
    return bounds


def resolution_to_shape(file: "str | gpd.GeoSeries", resolution: tuple[float, float]) -> tuple[int, int]:
    """Convert a target ground sampling distance into an output raster shape.

    Args:
        file (str | gpd.GeoSeries): Raster path, or a GeoSeries whose total
            bounds define the area of interest.
        resolution (tuple[float, float]): ``(x, y)`` resolution in metres.

    Returns:
        tuple[int, int]: ``(width, height)`` in pixels (projected extent
            divided by ``resolution``, rounded up).
    """
    img_bounds = raster_bounds(file) if isinstance(file, str) else file.copy()
    img_bounds = img_bounds.to_crs(img_bounds.estimate_utm_crs())
    minx, miny, maxx, maxy = img_bounds.total_bounds
    return (
        int(np.ceil((maxx - minx) / resolution[0])),
        int(np.ceil((maxy - miny) / resolution[1])),
    )


def resolve_nodata(file: str, nodata: float | None = None, sentinel_threshold: float = -300.0, preview_pixels: int = 2_000_000) -> float:
    """Resolve the nodata sentinel to use for a raster.

    Priority order: an explicitly given ``nodata`` value wins outright;
    otherwise the value declared in the raster's own metadata (``rasterio``'s
    ``src.nodata``, which may be ``None``, ``nan``, or a numeric sentinel) is
    used; only if neither is available is a value **inferred** from the data,
    since real-world DSM/DTM tiles are not always tagged with a nodata value
    even though they contain one (commonly ``NaN``, or a very negative
    sentinel like ``-9999`` or ``-1000``).

    Inference reads a downsampled preview (roughly ``preview_pixels`` pixels)
    of band 1 and: if any ``NaN`` is present, ``NaN`` is inferred; otherwise,
    if the minimum finite value is below ``sentinel_threshold`` (a real
    terrain/roof elevation is never that low), that minimum is inferred as
    the nodata sentinel; otherwise no nodata value is assumed (``NaN``, i.e.
    "no sentinel pixels found"). Whenever a value is *inferred* (not read
    from metadata), a ``UserWarning`` reports how many preview pixels (count
    and percentage) matched it, so silent misinterpretation of legitimate low
    elevations as nodata can be caught.

    Args:
        file (str): Path to the raster.
        nodata (float | None): Explicit nodata value, or ``None`` to resolve automatically.
        sentinel_threshold (float): Elevation below which a value can only be
            a nodata sentinel.
        preview_pixels (int): Approximate number of pixels read for inference.

    Returns:
        float: The resolved nodata value (possibly ``nan``).
    """
    if nodata is not None:
        return nodata

    with rio.open(file) as src:
        if src.nodata is not None:
            return float(src.nodata)

        scale = max(1, int(np.ceil(np.sqrt((src.width * src.height) / preview_pixels))))
        preview = src.read(1, out_shape=(max(1, src.height // scale), max(1, src.width // scale)), resampling=rio.enums.Resampling.nearest)

    total = preview.size
    nan_count = int(np.isnan(preview).sum())
    if nan_count > 0:
        warnings.warn(
            f"{file}: no nodata value in raster metadata; inferred NaN as nodata "
            f"({nan_count} pixels, {100 * nan_count / total:.2f}% of a downsampled preview).",
            UserWarning,
        )
        return np.nan

    finite = preview[np.isfinite(preview)]
    if len(finite) == 0:
        return np.nan

    minimum = float(np.min(finite))
    if minimum < sentinel_threshold:
        count = int(np.sum(finite == minimum))
        warnings.warn(
            f"{file}: no nodata value in raster metadata; inferred {minimum} as nodata "
            f"({count} pixels, {100 * count / total:.2f}% of a downsampled preview).",
            UserWarning,
        )
        return minimum

    return np.nan


def sample_raster(
    file: str,
    geometry: gpd.GeoSeries | None,
    resolution: tuple[float, float] | None = None,
    shape: tuple[int, int] | None = None,
    nodata: float = np.nan,
    function: Callable | None = None,
    all_touched: bool = False,
    crop: bool = True,
) -> pd.Series:
    """Sample raster pixel values under a set of geometries.

    Resamples the raster to ``resolution`` (or ``shape``) once, then, for each
    geometry, masks the resampled raster (``rasterio.mask.mask``) and either
    returns the raw ``(bands, rows, cols)`` pixel window or reduces it with
    ``function``.

    Args:
        file (str): Path to the raster to sample.
        geometry (gpd.GeoSeries | None): Geometries to sample under, one window
            per row. If ``None``, the whole (resampled) raster array is returned.
        resolution (tuple[float, float] | None): Target ``(x, y)`` ground
            sampling distance. Ignored if ``shape`` is given; if both are
            ``None`` the native resolution is used.
        shape (tuple[int, int] | None): Target ``(width, height)`` in pixels;
            takes priority over ``resolution``.
        nodata (float): Value assigned to pixels outside each geometry.
        function (Callable | None): Optional reducer called as
            ``function(pixel_array)``; tuple results become a ``pandas.Series``.
        all_touched (bool): Passed to ``rasterio.mask.mask``: include every
            pixel touched by the geometry, not only those with centres inside.
        crop (bool): If ``True``, crop the output window to the geometry bounds.

    Returns:
        pd.Series: One sampled/reduced value (or pixel array) per geometry,
            aligned with ``geometry``.
    """
    if geometry is None:
        with rio.open(file) as src:
            if shape is None and resolution is not None:
                shape = resolution_to_shape(file, resolution)
            if shape is None:
                return src.read()
            return src.read(out_shape=(src.count, shape[1], shape[0]), resampling=rio.enums.Resampling.bilinear)

    index = geometry.index
    reduced = []
    for window in iter_windows(file, geometry, resolution=resolution, shape=shape, nodata=nodata, all_touched=all_touched, crop=crop):
        values = function(window) if function is not None else window
        if isinstance(values, tuple):
            values = pd.Series(values)
        reduced.append(values)
    return pd.Series(reduced, index=index)


def iter_windows(
    file: str,
    geometry: gpd.GeoSeries,
    resolution: tuple[float, float] | None = None,
    shape: tuple[int, int] | None = None,
    nodata: float = np.nan,
    all_touched: bool = False,
    crop: bool = True,
):
    """Yield one masked raster window per geometry, without ever holding them all in memory at once.

    This is the memory-conscious core :func:`sample_raster` is built on: it
    opens the (optionally once-resampled) raster a single time and, for each
    geometry, masks and yields just that one window, immediately discardable
    by the caller before the next is read. Prefer this directly over
    ``sample_raster(..., function=None)`` whenever raw pixel windows (rather
    than an already-reduced scalar per geometry) are needed for many
    geometries -- e.g. per-building roof segmentation -- since collecting
    every raw window into a list/Series first can exhaust memory on a large
    footprint dataset.

    Args:
        file (str): Path to the raster to sample.
        geometry (gpd.GeoSeries): Geometries to sample under, one window per row, in order.
        resolution (tuple[float, float] | None): Target ``(x, y)`` ground sampling
            distance; see :func:`sample_raster`.
        shape (tuple[int, int] | None): Target ``(width, height)`` in pixels;
            takes priority over ``resolution``.
        nodata (float): Value assigned to pixels outside each geometry.
        all_touched (bool): Passed through to ``rasterio.mask.mask``.
        crop (bool): If ``True``, crop each yielded window to its geometry's bounds.

    Yields:
        np.ndarray | None: One ``(bands, rows, cols)`` array per geometry, in
            order (``None`` for an empty or non-overlapping geometry).
    """
    with rio.open(file) as src:
        reprojected = geometry.geometry.to_crs(src.crs)

        if shape is None and resolution is not None:
            shape = resolution_to_shape(file, resolution)

        if shape is None:
            yield from _iter_masked(src, reprojected, nodata, all_touched, crop)
            return

        resampled = src.read(out_shape=(src.count, shape[1], shape[0]), resampling=rio.enums.Resampling.bilinear)
        new_transform = src.transform * src.transform.scale(src.width / resampled.shape[2], src.height / resampled.shape[1])
        with rio.io.MemoryFile() as memfile:
            with memfile.open(
                driver="GTiff",
                count=src.count,
                dtype=resampled.dtype,
                crs=src.crs,
                transform=new_transform,
                width=resampled.shape[2],
                height=resampled.shape[1],
            ) as memsrc:
                memsrc.write(resampled)
                del resampled
                yield from _iter_masked(memsrc, reprojected, nodata, all_touched, crop)


def _iter_masked(src, geometry: gpd.GeoSeries, nodata: float, all_touched: bool, crop: bool):
    """Mask an open raster with each geometry in turn.

    Args:
        src (rio.io.DatasetReader): Open raster dataset.
        geometry (gpd.GeoSeries): Geometries in the raster's CRS.
        nodata (float): Value assigned to pixels outside each geometry.
        all_touched (bool): Passed through to ``rasterio.mask.mask``.
        crop (bool): Crop each window to its geometry's bounds.

    Yields:
        np.ndarray | None: Masked window per geometry, ``None`` if empty or
            non-overlapping.
    """
    for geom in geometry:
        if geom is None or geom.is_empty:
            yield None
            continue
        try:
            values, _ = rio.mask.mask(src, shapes=[geom], crop=crop, nodata=nodata, all_touched=all_touched)
        except Exception as exc:
            if "Input shapes do not overlap raster" not in str(exc):
                raise
            values = None
        yield values


def save_raster(output_path: str, array: np.ndarray, bounds: gpd.GeoSeries, driver: str = "GTiff", nodata: float | None = None) -> None:
    """Write a ``(bands, rows, cols)`` or ``(rows, cols)`` array to a georeferenced raster.

    Args:
        output_path (str): Destination file path (extension is derived from ``driver``).
        array (np.ndarray): Pixel data, shape ``(rows, cols)`` or ``(bands, rows, cols)``.
        bounds (gpd.GeoSeries): Total bounds and CRS define the raster extent.
        driver (str): GDAL driver name: ``"GTiff"``, ``"PNG"`` or ``"JPEG"``.
        nodata (float | None): Nodata value to store in the raster metadata.

    Raises:
        ValueError: If ``driver`` is unsupported or ``array`` has a bad shape.
    """
    driver_map = {"GTiff": (".tif", "GTiff"), "tif": (".tif", "GTiff"), ".tif": (".tif", "GTiff"),
                  "PNG": (".png", "PNG"), "png": (".png", "PNG"), ".png": (".png", "PNG"),
                  "JPEG": (".jpg", "JPEG"), "jpg": (".jpg", "JPEG"), ".jpg": (".jpg", "JPEG")}
    if driver not in driver_map:
        raise ValueError(f"driver {driver} not implemented")
    extension, driver = driver_map[driver]
    output_path = output_path.rsplit(".", 1)[0] + extension

    if array.ndim == 2:
        array = array[np.newaxis, :, :]
    if array.ndim != 3:
        raise ValueError(f"array must have shape (rows, cols) or (bands, rows, cols), got {array.shape}")
    n_bands, height, width = array.shape
    if n_bands > 3:
        raise ValueError("array should have shape (n_bands, rows, cols) with n_bands <= 3")

    minx, miny, maxx, maxy = bounds.total_bounds
    transform = rio.transform.from_bounds(minx, miny, maxx, maxy, width, height)

    with rio.open(
        output_path, "w", driver=driver, height=height, width=width, count=n_bands,
        dtype=array.dtype, crs=bounds.crs, transform=transform, nodata=nodata,
    ) as dst:
        dst.write(array)


def grid_transform(img_bounds: gpd.GeoSeries, resolution: tuple[float, float]) -> tuple["rio.Affine", tuple[int, int]]:
    """Affine transform and ``(width, height)`` of the working grid used by :mod:`building_height.dtm`.

    The grid spans ``img_bounds.total_bounds`` exactly, split into
    :func:`resolution_to_shape` pixels -- the same convention
    :func:`save_raster` uses when writing a DTM, so an array produced on this
    grid is written back to exactly the same pixels.

    Args:
        img_bounds (gpd.GeoSeries): Working extent, in a projected CRS.
        resolution (tuple[float, float]): ``(x, y)`` target pixel size in metres.

    Returns:
        tuple[rio.Affine, tuple[int, int]]: ``(transform, (width, height))``.
    """
    width, height = resolution_to_shape(img_bounds, resolution)
    transform = rio.transform.from_bounds(*img_bounds.total_bounds, width, height)
    return transform, (width, height)


def read_on_grid(
    file: str,
    img_bounds: gpd.GeoSeries,
    resolution: tuple[float, float],
    resampling: "rio.enums.Resampling | None" = None,
    nodata: float | None = None,
) -> np.ndarray:
    """Read band 1 of a raster warped onto the working grid, with nodata as ``NaN``.

    Unlike reading a whole raster with a bare ``out_shape`` (which only
    rescales it), this properly **reprojects and crops** it onto the grid
    defined by ``img_bounds`` and ``resolution`` (see :func:`grid_transform`),
    so it is correct whatever the source CRS (e.g. a drone DSM delivered in
    EPSG:4326) and whatever area of interest was chosen.

    Args:
        file (str): Path (or GDAL dataset name) of the raster to read.
        img_bounds (gpd.GeoSeries): Working extent, in a projected CRS.
        resolution (tuple[float, float]): ``(x, y)`` target pixel size in metres.
        resampling (rio.enums.Resampling | None): Resampling method. Defaults to
            ``average`` when downsampling and ``bilinear`` otherwise.
        nodata (float | None): Source nodata value; defaults to
            :func:`resolve_nodata`.

    Returns:
        np.ndarray: ``float64`` array of shape ``(height, width)``, ``NaN`` where
            the source has no data or does not cover the grid.
    """
    from rasterio.warp import reproject, transform_bounds

    transform, (width, height) = grid_transform(img_bounds, resolution)
    destination = np.full((height, width), np.nan, dtype=np.float64)
    if nodata is None:
        nodata = resolve_nodata(file)
    with rio.open(file) as src:
        if resampling is None:
            left, bottom, right, top = transform_bounds(src.crs, img_bounds.crs, *src.bounds)
            src_res = min((right - left) / src.width, (top - bottom) / src.height)
            resampling = rio.enums.Resampling.average if src_res < 0.75 * min(resolution) else rio.enums.Resampling.bilinear
        src_nodata = None if nodata is None or np.isnan(nodata) else nodata
        reproject(
            source=rio.band(src, 1),
            destination=destination,
            src_transform=src.transform,
            src_crs=src.crs,
            src_nodata=src_nodata,
            dst_transform=transform,
            dst_crs=img_bounds.crs,
            dst_nodata=np.nan,
            resampling=resampling,
            num_threads=4,
        )
    return destination
