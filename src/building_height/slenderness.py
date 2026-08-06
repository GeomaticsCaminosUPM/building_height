"""Building height slenderness (aspect ratio).

Slenderness relates a building's vertical extent to its horizontal footprint
size and is a standard proxy for dynamic/seismic sensitivity (slender
buildings have longer fundamental periods and are more prone to
overturning/P-delta effects). It is defined here as::

    slenderness = building_height / a

where ``a`` is the horizontal characteristic length of the footprint, taken
as the **longer side of its minimum-area rotated bounding box**. That
measurement is delegated entirely to the
`footprint_attributes <https://github.com/GeomaticsCaminosUPM/footprint_attributes>`_
package (``footprint_attributes.direction.bbox``), which computes the minimum
rotated bounding box per footprint and returns its two side lengths
``L1`` (the longer side) and ``L2`` (the shorter side) together with their
directions -- this module simply takes ``a = L1`` (equivalently
``max(L1, L2)``, since ``footprint_attributes`` already orders them) and
divides the building height by it.
"""

from __future__ import annotations

import geopandas as gpd
import numpy as np
from footprint_attributes import direction


def slenderness(footprints: gpd.GeoDataFrame, height_column: str = "building_height") -> list[float]:
    """Compute height / horizontal-size slenderness for a set of footprints.

    Args:
        footprints: GeoDataFrame of building footprint polygons with a
            ``height_column`` holding each building's height.
        height_column: Name of the column in ``footprints`` holding building height.

    Returns:
        A list aligned with ``footprints.index``: ``height / a``, where ``a``
        is the longer side of each footprint's minimum rotated bounding box
        (from ``footprint_attributes.direction.bbox``).
    """
    L1, _, L2, _, _ = direction.bbox(footprints, mode="all")
    a = np.maximum(np.asarray(L1, dtype=float), np.asarray(L2, dtype=float))
    heights = footprints[height_column].to_numpy(dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        result = np.where(a > 0, heights / a, np.nan)
    return list(result)
