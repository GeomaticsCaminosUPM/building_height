"""Per-pixel elevation gradient field for a footprint's DSM window.

Turns a raw elevation array into a ``(magnitude, bearing)`` gradient field,
filling nodata gaps with their nearest valid neighbour first so the
discontinuity detector in :mod:`building_height.roof_parts._segment` is not
confused by data holes. See :func:`building_height._geometry.bearing_from_vector`
for the north/east convention used to turn the raw row/column derivatives
into a compass bearing.
"""

from __future__ import annotations

import numpy as np
import scipy.ndimage

from .._geometry import bearing_from_vector


def gradient_field(elevation: np.ndarray, invalid: np.ndarray, resolution: tuple[float, float]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute a smoothed gradient magnitude and bearing field for one elevation window.

    Args:
        elevation (np.ndarray): 2-D elevation array.
        invalid (np.ndarray): Boolean mask, ``True`` where ``elevation`` is nodata/NaN.
        resolution (tuple[float, float]): ``(x, y)`` pixel size in metres.

    Returns:
        tuple[np.ndarray, np.ndarray, np.ndarray]: ``(magnitude, bearing_deg, magnitude_smoothed)``: raw gradient
            magnitude, gradient bearing in degrees (``[0, 360)``, clockwise from
            north), and a 3x3-median-filtered magnitude used for discontinuity
            detection.
    """
    filled = elevation.copy()
    if invalid.any():
        idx = scipy.ndimage.distance_transform_edt(invalid, return_distances=False, return_indices=True)
        filled = elevation[tuple(idx)]

    # Row index increases southward (row 0 is the raster window's north edge),
    # so the north-pointing derivative is the negative of the raw row-axis one;
    # the column-axis derivative already points east.
    gy_south = np.gradient(filled, resolution[1], axis=0)
    gx_east = np.gradient(filled, resolution[0], axis=1)
    gy_north = -gy_south

    magnitude = np.sqrt(gx_east**2 + gy_north**2)
    bearing_deg = bearing_from_vector(gx_east, gy_north)
    magnitude_smoothed = scipy.ndimage.median_filter(magnitude, size=3)

    return magnitude, bearing_deg, magnitude_smoothed
