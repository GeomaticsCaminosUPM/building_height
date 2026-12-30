"""Building height per footprint from a DSM/DTM pair.

Two ways:

- :func:`height_statistics` (used by :mod:`building_height.pipeline`):
  ``DSM - DTM`` pixel by pixel inside each footprint, then a robust
  statistic of those values. Correct on sloping ground.
- :func:`building_height`: ``roof_elevation - ground_elevation``, with the
  roof from the DSM inside the footprint (:func:`roof_elevation`) and the
  ground from the DTM in a ring around it (:func:`ground_elevation`).

Robust statistic (``height`` / ``roof_elevation``): erode the footprint by
``edge_buffer`` (drops edge pixels), histogram the values in ``bins``
equal-width bins, keep bins with at least ``min_pixel_fraction`` of the
pixels, and return the median of the pixels in the **highest** kept bin.
This ignores antennas, water tanks, courtyards and edge noise, and returns
the main top roof level.

Heights below ``min_height`` (default 0) are physically implausible and set
to ``NaN`` with a ``UserWarning``; ``min_height=None`` keeps them.
"""

from __future__ import annotations

import warnings

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio as rio

from . import defaults
from ._raster import resolve_nodata, sample_raster

_FLAT = 0.01
"""Value range (metres) below which a histogram has nothing to separate."""


def _mode_elevation(pixels: np.ndarray, nodata: float, min_pixel_fraction: float, bins: int, highest: bool) -> float | None:
    """Robust elevation from the highest (or lowest) sufficiently-populated histogram mode.

    Args:
        pixels (np.ndarray): Sampled pixel values.
        nodata (float): Nodata sentinel to ignore.
        min_pixel_fraction (float): Minimum pixel fraction a mode must hold.
        bins (int): Number of histogram bins.
        highest (bool): Pick the highest mode if ``True``, else the lowest.

    Returns:
        float | None: Median of the pixels in the selected mode, or ``None``.
    """
    valid = pixels[(pixels != nodata) & ~np.isnan(pixels)]
    if len(valid) == 0:
        return None
    if np.ptp(valid) < _FLAT:
        return float(np.median(valid))

    hist, bin_edges = np.histogram(valid, bins=bins)
    fractions = hist / hist.sum()

    candidate_bins = np.where(fractions >= min_pixel_fraction)[0]
    if len(candidate_bins) == 0:
        # No mode is populated enough: fall back to the overall median, which
        # is only reliable if the pixel population is reasonably homogeneous.
        spread = bin_edges[-1] - bin_edges[0]
        if spread < 10 * np.median(np.abs(np.diff(bin_edges))):
            return float(np.median(valid))
        return None

    b = candidate_bins.max() if highest else candidate_bins.min()
    window = valid[(valid >= bin_edges[b]) & (valid <= bin_edges[b + 1])]
    return float(np.median(window)) if len(window) else None


def roof_elevation(
    dsm_path: str,
    footprints: gpd.GeoSeries,
    resolution: tuple[float, float] = defaults.DTM.RESOLUTION,
    edge_buffer: float = defaults.Height.EDGE_BUFFER,
    min_pixel_fraction: float = defaults.Height.MIN_PIXEL_FRACTION,
    bins: int = defaults.Height.HISTOGRAM_BINS,
    nodata: float = defaults.DTM.NODATA,
) -> list[float | None]:
    """Estimate a robust roof elevation per footprint from the DSM.

    Args:
        dsm_path (str): Path to the DSM raster.
        footprints (gpd.GeoSeries): Building footprint polygons.
        resolution (tuple[float, float]): ``(x, y)`` sampling resolution in metres.
        edge_buffer (float): Inward buffer (metres) applied to each footprint before
            sampling, to discard boundary-mixed pixels.
        min_pixel_fraction (float): Minimum fraction of sampled pixels a histogram
            mode must contain to count as a roof plane rather than noise.
        bins (int): Number of histogram bins used to detect modes.
        nodata (float): Nodata sentinel in the DSM.

    Returns:
        list[float | None]: Roof elevation per footprint (aligned with
            ``footprints.index``), ``None`` if it could not be determined.
    """
    nodata = resolve_nodata(dsm_path, nodata)
    gdf = gpd.GeoDataFrame({"_id": range(len(footprints))}, geometry=footprints.geometry, crs=footprints.crs)
    gdf = gdf.to_crs(gdf.estimate_utm_crs())
    eroded = gdf.geometry.buffer(-edge_buffer)
    sample_geom = gpd.GeoSeries(np.where(eroded.is_empty, gdf.geometry, eroded), crs=gdf.crs)

    def reduce(pixels):
        """Roof elevation (highest mode) of one window, or ``None``.

        Args:
            pixels (np.ndarray | None): ``(bands, rows, cols)`` window, ``None`` if empty.

        Returns:
            float | None: Roof elevation.
        """
        if pixels is None:
            return None
        return _mode_elevation(pixels[0, :, :], nodata, min_pixel_fraction, bins, highest=True)

    values = sample_raster(dsm_path, sample_geom, resolution=resolution, crop=True, nodata=nodata, function=reduce)
    return list(values)


def ground_elevation(
    dtm_path: str,
    footprints: gpd.GeoSeries,
    resolution: tuple[float, float] = defaults.DTM.RESOLUTION,
    buffer: float = defaults.Height.GROUND_BUFFER,
    nodata: float = defaults.DTM.NODATA,
) -> list[float | None]:
    """Estimate the ground elevation a building sits on, from a ring around its footprint.

    Args:
        dtm_path (str): Path to the DTM raster (e.g. produced by :mod:`building_height.dtm`).
        footprints (gpd.GeoSeries): Building footprint polygons.
        resolution (tuple[float, float]): ``(x, y)`` sampling resolution in metres.
        buffer (float): Outward ring width (metres) sampled around each footprint.
        nodata (float): Nodata sentinel in the DTM.

    Returns:
        list[float | None]: Median DTM elevation of the ring around each
            footprint (aligned with ``footprints.index``), ``None`` if unavailable.
    """
    nodata = resolve_nodata(dtm_path, nodata)
    gdf = gpd.GeoDataFrame({"_id": range(len(footprints))}, geometry=footprints.geometry, crs=footprints.crs)
    gdf = gdf.to_crs(gdf.estimate_utm_crs())
    ring = gdf.geometry.buffer(buffer).difference(gdf.geometry)

    def reduce(pixels):
        """Median valid elevation of one window, or ``None``.

        Args:
            pixels (np.ndarray | None): ``(bands, rows, cols)`` window, ``None`` if empty.

        Returns:
            float | None: Ground elevation.
        """
        if pixels is None:
            return None
        valid = pixels[0, :, :]
        valid = valid[(valid != nodata) & ~np.isnan(valid)]
        return float(np.median(valid)) if len(valid) else None

    values = sample_raster(dtm_path, gpd.GeoSeries(ring, crs=gdf.crs), resolution=resolution, crop=True, nodata=nodata, function=reduce)
    return list(values)


def building_height(
    dsm_path: str,
    dtm_path: str,
    footprints: gpd.GeoDataFrame,
    resolution: tuple[float, float] = defaults.DTM.RESOLUTION,
    edge_buffer: float = defaults.Height.EDGE_BUFFER,
    ground_buffer: float = defaults.Height.GROUND_BUFFER,
    min_pixel_fraction: float = defaults.Height.MIN_PIXEL_FRACTION,
    nodata: float = defaults.DTM.NODATA,
    min_height: float | None = defaults.Height.MIN_HEIGHT,
) -> gpd.GeoDataFrame:
    """Compute building height and its supporting elevations for a set of footprints.

    Args:
        dsm_path (str): Path to the DSM raster.
        dtm_path (str): Path to the DTM raster, e.g. from :func:`building_height.dtm.from_streets`
            or :func:`building_height.dtm.from_statistics`.
        footprints (gpd.GeoDataFrame): Building footprint polygons.
        resolution (tuple[float, float]): ``(x, y)`` sampling resolution in metres.
        edge_buffer (float): Inward buffer (metres) for the roof, see :func:`roof_elevation`.
        ground_buffer (float): Outward ring width (metres) for the ground, see
            :func:`ground_elevation`.
        min_pixel_fraction (float): Minimum histogram-mode pixel fraction, see
            :func:`roof_elevation`.
        nodata (float): Nodata sentinel shared by the DSM and DTM.
        min_height (float | None): Heights below this (including negative) are
            set to ``NaN`` as unreliable (see "Negative heights" in the module
            docstring). ``None`` keeps raw values.

    Returns:
        gpd.GeoDataFrame: Copy of ``footprints`` with ``roof_elevation``,
            ``ground_elevation`` and ``building_height`` columns.
    """
    result = footprints.copy()
    result["roof_elevation"] = roof_elevation(dsm_path, footprints.geometry, resolution, edge_buffer, min_pixel_fraction, nodata=nodata)
    result["ground_elevation"] = ground_elevation(dtm_path, footprints.geometry, resolution, ground_buffer, nodata=nodata)
    result["building_height"] = result["roof_elevation"] - result["ground_elevation"]

    if min_height is not None:
        implausible = result["building_height"] < min_height
        n_implausible = int(implausible.sum())
        if n_implausible > 0:
            warnings.warn(
                f"{n_implausible} of {len(result)} buildings had an implausible height "
                f"(< {min_height} m, including any negative) and were set to NaN. This "
                "usually means an unreliable roof read or DTM interpolation ambiguity "
                "for those specific buildings -- see the building_height.height module "
                "docstring's \"Negative heights\" section.",
                UserWarning,
            )
        result.loc[implausible, "building_height"] = np.nan

    return result


def _footprint_labels(geometries: gpd.GeoSeries, transform, shape: tuple[int, int], edge_buffer: float) -> np.ndarray:
    """Rasterize footprints as integer labels (0 = none), eroded by ``edge_buffer``.

    A footprint whose eroded polygon is empty or covers no pixel centre falls
    back to its full polygon, and then to every touched pixel, so even a very
    small building still gets a value.

    Args:
        geometries (gpd.GeoSeries): Footprint polygons in a projected CRS.
        transform (affine.Affine): Raster transform of the target grid.
        shape (tuple[int, int]): ``(rows, cols)`` of the target grid.
        edge_buffer (float): Inward buffer in metres.

    Returns:
        np.ndarray: ``int32`` label raster, footprint ``i`` labelled ``i + 1``.
    """
    import rasterio.features

    rows, cols = shape
    labels = np.zeros((rows, cols), dtype=np.int32)
    eroded = geometries.buffer(-edge_buffer)
    shapes = [(g, i + 1) for i, g in enumerate(eroded) if g is not None and not g.is_empty]
    if shapes:
        labels = rasterio.features.rasterize(shapes, out_shape=(rows, cols), transform=transform, fill=0, dtype=np.int32)
    for all_touched in (False, True):
        present = np.zeros(len(geometries) + 1, dtype=bool)
        present[np.unique(labels)] = True
        missing = [i for i in range(len(geometries)) if not present[i + 1] and not geometries.iloc[i].is_empty]
        if not missing:
            break
        extra = rasterio.features.rasterize(
            [(geometries.iloc[i], i + 1) for i in missing], out_shape=(rows, cols), transform=transform,
            fill=0, dtype=np.int32, all_touched=all_touched,
        )
        labels = np.where(extra > 0, extra, labels)
    return labels


HEIGHT_STATISTICS = ("height", "height_median", "height_mean", "height_p90", "height_max", "height_std",
                     "roof_elevation", "ground_elevation", "n_pixels")
"""Columns returned by :func:`height_statistics`."""


def height_statistics(
    dsm_path: str,
    dtm_path: str,
    footprints: gpd.GeoDataFrame | gpd.GeoSeries,
    resolution: tuple[float, float] = defaults.Height.STATS_RESOLUTION,
    edge_buffer: float = defaults.Height.EDGE_BUFFER,
    min_pixel_fraction: float = defaults.Height.MIN_PIXEL_FRACTION,
    bins: int = defaults.Height.HISTOGRAM_BINS,
    min_height: float | None = defaults.Height.MIN_HEIGHT,
    tile_size: float = defaults.Height.STATS_TILE_SIZE,
    dsm_nodata: float | None = defaults.DTM.NODATA,
) -> pd.DataFrame:
    """Per-footprint statistics of the normalized DSM (``DSM - DTM``).

    Unlike :func:`building_height` (roof statistic minus the DTM sampled in
    a ring *around* the footprint), the subtraction here is done **pixel by
    pixel** *inside* the footprint, so the terrain directly under each roof
    pixel is used -- correct on sloping ground, and the natural way to use a
    DTM that is defined under the buildings (every method in
    :mod:`building_height.dtm` interpolates it there; method 3 stamps each
    building's own ring elevation there).

    Both rasters are warped onto a common grid at ``resolution`` (DSM
    averaged when downsampling, DTM bilinear), tile by tile (``tile_size``
    metres) so memory stays bounded. Footprints are eroded by
    ``edge_buffer`` to drop wall/edge mixed pixels (falling back to the full
    polygon for buildings too small to erode).

    The main ``height`` is the same robust statistic as :func:`roof_elevation`
    (median of the highest histogram mode holding at least
    ``min_pixel_fraction`` of the pixels, ignoring antennas, water tanks and
    edge artifacts) applied to the normalized heights. The other columns are
    plain statistics for QA and alternative definitions.

    Args:
        dsm_path (str): Path to the DSM raster (any CRS).
        dtm_path (str): Path to the DTM raster (any CRS).
        footprints (gpd.GeoDataFrame | gpd.GeoSeries): Building footprint polygons.
        resolution (tuple[float, float]): ``(x, y)`` pixel size (metres) of the common grid.
        edge_buffer (float): Inward buffer (metres) applied to each footprint.
        min_pixel_fraction (float): Minimum histogram-mode pixel fraction for ``height``.
        bins (int): Histogram bins for ``height``.
        min_height (float | None): ``height`` values below this are set to ``NaN``
            (``None`` keeps every value).
        tile_size (float): Processing tile size in metres.
        dsm_nodata (float | None): DSM nodata value (auto-resolved if ``None``).

    Returns:
        pd.DataFrame: Indexed like ``footprints`` with the columns in
            :data:`HEIGHT_STATISTICS`: ``height`` (robust), ``height_median``,
            ``height_mean``, ``height_p90``, ``height_max``, ``height_std`` (all of
            ``DSM - DTM`` in metres), ``roof_elevation`` (robust DSM mode),
            ``ground_elevation`` (median DTM under the footprint) and ``n_pixels``.
    """
    from shapely.geometry import box

    from ._raster import read_on_grid, resolve_nodata

    dsm_nodata = resolve_nodata(dsm_path, dsm_nodata)
    dtm_nodata = resolve_nodata(dtm_path, None)
    geoms = gpd.GeoSeries(footprints.geometry.values, crs=footprints.crs)
    geoms = geoms.to_crs(geoms.estimate_utm_crs())
    out = pd.DataFrame(np.nan, index=footprints.index, columns=list(HEIGHT_STATISTICS))
    out["n_pixels"] = 0

    centroids = geoms.centroid
    tile_key = list(zip(np.floor(centroids.x / tile_size).astype(int), np.floor(centroids.y / tile_size).astype(int)))
    tiles: dict = {}
    for position, key in enumerate(tile_key):
        tiles.setdefault(key, []).append(position)

    margin = 2 * max(resolution)
    for positions in tiles.values():
        tile_geoms = geoms.iloc[positions].reset_index(drop=True)
        minx, miny, maxx, maxy = tile_geoms.total_bounds
        tile_bounds = gpd.GeoSeries([box(minx - margin, miny - margin, maxx + margin, maxy + margin)], crs=geoms.crs)
        dsm = read_on_grid(dsm_path, tile_bounds, resolution, nodata=dsm_nodata)
        dtm = read_on_grid(dtm_path, tile_bounds, resolution, resampling=rio.enums.Resampling.bilinear, nodata=dtm_nodata)
        transform = rio.transform.from_bounds(*tile_bounds.total_bounds, dsm.shape[1], dsm.shape[0])
        labels = _footprint_labels(tile_geoms, transform, dsm.shape, edge_buffer)

        ndsm = dsm - dtm
        flat_labels = labels.ravel()
        keep = (flat_labels > 0) & np.isfinite(ndsm.ravel())
        order = np.argsort(flat_labels[keep], kind="stable")
        lab = flat_labels[keep][order]
        nd = ndsm.ravel()[keep][order]
        ds = dsm.ravel()[keep][order]
        dt = dtm.ravel()[keep][order]
        starts = np.searchsorted(lab, np.arange(1, len(tile_geoms) + 2))
        for local, position in enumerate(positions):
            a, b = starts[local], starts[local + 1]
            if b <= a:
                continue
            row = footprints.index[position]
            values = nd[a:b]
            out.loc[row, "height"] = _mode_elevation(values, np.nan, min_pixel_fraction, bins, highest=True)
            out.loc[row, "height_median"] = float(np.median(values))
            out.loc[row, "height_mean"] = float(np.mean(values))
            out.loc[row, "height_p90"] = float(np.percentile(values, 90))
            out.loc[row, "height_max"] = float(np.max(values))
            out.loc[row, "height_std"] = float(np.std(values))
            out.loc[row, "roof_elevation"] = _mode_elevation(ds[a:b], np.nan, min_pixel_fraction, bins, highest=True)
            out.loc[row, "ground_elevation"] = float(np.median(dt[a:b]))
            out.loc[row, "n_pixels"] = int(b - a)

    out["height"] = out["height"].astype(float)
    if min_height is not None:
        implausible = out["height"] < min_height
        if implausible.any():
            warnings.warn(
                f"{int(implausible.sum())} of {len(out)} buildings had a height < {min_height} m and were set to NaN.",
                UserWarning,
            )
        out.loc[implausible, "height"] = np.nan
    return out
