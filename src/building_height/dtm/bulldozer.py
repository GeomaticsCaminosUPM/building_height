"""Bulldozer, the DTM tool of CNES (Lallement et al., 2023), a multi-scale cloth on the DSM.

It is an optional dependency, installed with the ``bulldozer`` extra. The DSM
is given with the footprints and pits already interpolated.
"""

from __future__ import annotations

import contextlib
import io
import tempfile
from collections.abc import Iterator
from pathlib import Path
from unittest import mock

import geopandas as gpd
import numpy as np

from .. import defaults
from .._raster import read_on_grid, save_raster
from ._ground import dtm_from_ground, load_scene


@contextlib.contextmanager
def _contained() -> Iterator[None]:
    """Drop the log of every step and keep the matplotlib backend.

    Bulldozer sets its own backend when imported. In a notebook that stops the plots, even if it is set back.
    """
    import matplotlib

    with (
        mock.patch.object(matplotlib, "use"),
        contextlib.redirect_stdout(io.StringIO()),
        contextlib.redirect_stderr(io.StringIO()),
    ):
        yield


def from_bulldozer(
    dsm_path: str,
    resolution: tuple[float, float] = defaults.DTM.RESOLUTION,
    footprints: gpd.GeoSeries | None = None,
    buffer: float = defaults.DTMFilter.BUILDING_BUFFER,
    max_object_size: float = defaults.DTMBulldozer.MAX_OBJECT_SIZE,
    max_ground_slope: float = defaults.DTMBulldozer.MAX_GROUND_SLOPE,
    workers: int | None = None,
    max_depression_depth: float | None = defaults.DTM.MAX_DEPRESSION_DEPTH,
    smooth: bool = defaults.DTMFilter.SMOOTH,
    smoothing_sigma: float = defaults.DTMFilter.SMOOTHING_SIGMA,
    nodata: float = defaults.DTM.NODATA,
    area_of_interest: gpd.GeoSeries | None = None,
) -> np.ndarray:
    """DTM with Bulldozer.

    Args:
        dsm_path (str): Path to the DSM raster.
        resolution (tuple[float, float]): ``(x, y)`` output resolution in metres.
        footprints (gpd.GeoSeries | None): Building footprints. Their pixels are never ground.
        buffer (float): Distance (metres) added around every footprint.
        max_object_size (float): Width (metres) of the largest object to remove.
        max_ground_slope (float): Largest expected terrain slope (percent).
        workers (int | None): Processes to use. ``None`` lets Bulldozer choose.
        max_depression_depth (float | None): Closed depressions deeper than this (metres)
            are never ground. ``None`` disables the check.
        smooth (bool): Whether to Gaussian-smooth the DTM.
        smoothing_sigma (float): Gaussian sigma in metres.
        nodata (float): Nodata value of the DSM (auto-resolved if ``None``), also
            written to output pixels without data.
        area_of_interest (gpd.GeoSeries | None): Optional area restricting where the DTM is computed.

    Returns:
        np.ndarray: The DTM on the working grid.

    Raises:
        ImportError: If Bulldozer is not installed.
    """
    try:
        with _contained():
            from bulldozer import dsm_to_dtm
    except ImportError as error:
        raise ImportError("from_bulldozer needs the 'bulldozer' extra: pip install 'building_height[bulldozer]'") from error
    scene = load_scene(dsm_path, resolution, footprints, buffer, max_depression_depth, nodata, area_of_interest)
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "dsm.tif"
        save_raster(str(source), scene.surface.astype("float32"), scene.bounds, nodata=-32767.0)
        with _contained():
            dsm_to_dtm(
                dsm_path=str(source), output_dir=folder, max_object_size=max_object_size,
                max_ground_slope=max_ground_slope, nb_max_workers=workers, skip_preview=True,
            )
        scene.dsm = np.where(np.isfinite(scene.dsm), read_on_grid(str(Path(folder) / "dtm.tif"), scene.bounds, resolution), np.nan)
    scene.usable = np.isfinite(scene.dsm)
    return dtm_from_ground(scene, scene.usable, smooth, smoothing_sigma)
