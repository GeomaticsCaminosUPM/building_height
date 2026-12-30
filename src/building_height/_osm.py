"""OpenStreetMap street lines of an area and points along them.

The features are read by :mod:`pygeofeatures.osm`: from an extract on disk,
from Overpass for very small areas, else from a downloaded Geofabrik extract.
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import numpy as np
import shapely
from pygeofeatures.osm import load_features

# Same road-class groupings OSMnx uses to build its Overpass `custom_filter`
# for each `network_type`, reproduced here to choose the lines.
_HIGHWAY_CLASSES = {
    "drive": {
        "motorway", "trunk", "primary", "secondary", "tertiary", "unclassified",
        "residential", "motorway_link", "trunk_link", "primary_link",
        "secondary_link", "tertiary_link", "living_street", "road",
    },
    "drive_service": {
        "motorway", "trunk", "primary", "secondary", "tertiary", "unclassified",
        "residential", "motorway_link", "trunk_link", "primary_link",
        "secondary_link", "tertiary_link", "living_street", "road", "service",
    },
    "walk": {
        "footway", "steps", "pedestrian", "path", "living_street", "track",
        "residential", "service", "unclassified", "road",
    },
    "bike": {"cycleway", "path", "track", "living_street", "residential", "unclassified", "road", "service"},
}
_HIGHWAY_CLASSES["all"] = set.union(*_HIGHWAY_CLASSES.values())
_HIGHWAY_CLASSES["all_public"] = _HIGHWAY_CLASSES["all"]


def download_streets(
    area: gpd.GeoSeries,
    network_type: str = "drive",
    pbf: str | Path | None = None,
) -> gpd.GeoDataFrame:
    """The street lines that meet the bounds of an area.

    Args:
        area (gpd.GeoSeries): Area of interest (only its bounds are used).
        network_type (str): One of ``{"all", "all_public", "bike", "drive",
            "drive_service", "walk"}``, mirroring OSMnx's categories. Any
            other value keeps every ``highway``.
        pbf (str | Path | None): ``.osm.pbf`` file to read; ``None`` lets
            pygeofeatures choose the source.

    Returns:
        gpd.GeoDataFrame: LineStrings in the area's CRS if projected,
            otherwise its estimated UTM CRS.
    """
    crs = area.crs if area.crs.is_projected else area.estimate_utm_crs()
    classes = _HIGHWAY_CLASSES.get(network_type)
    tags = {"highway": sorted(classes) if classes else "*"}
    found = load_features(tags, tuple(area.to_crs(4326).total_bounds), pbf=pbf, elements=("way",))
    if len(found) == 0:
        return gpd.GeoDataFrame(geometry=[], crs=crs)
    lines = gpd.GeoSeries(shapely.from_wkb(found["geometry"].to_numpy()), crs=4326)
    # a closed way mapped as an area (a square) contributes its outline
    lines = lines.where(lines.geom_type == "LineString", lines.boundary)
    return gpd.GeoDataFrame(geometry=lines).to_crs(crs)


def sample_points_along_lines(lines: gpd.GeoSeries, interval: float) -> gpd.GeoSeries:
    """Discretize a set of lines into equally spaced points.

    Args:
        lines (gpd.GeoSeries): LineString/MultiLineString geometries, in a projected CRS.
        interval (float): Spacing between consecutive points, in CRS units (metres).

    Returns:
        gpd.GeoSeries: Points spaced ``interval`` apart along the union of
            ``lines``, in its CRS.
    """
    merged = lines.union_all()
    total_length = merged.length
    distances = np.arange(0, total_length, interval)
    points = [merged.interpolate(d) for d in distances]
    return gpd.GeoSeries(points, crs=lines.crs)
