"""Fetch OpenStreetMap street networks without going through the Overpass API.

``osmnx.graph_from_polygon``/``graph_from_bbox`` query the public Overpass
API, which is convenient but frequently slow or rate-limited for anything but
tiny, one-off requests. This module instead downloads a **raw OSM XML
extract** for the area of interest directly from the primary OpenStreetMap
API (``https://api.openstreetmap.org/api/0.6/map``) -- a plain, synchronous
HTTP GET against the live database, not the Overpass query layer -- and hands
that local file to ``osmnx.graph_from_xml`` to build the graph offline. This
is faster and more predictable for the "one DSM tile, one download" access
pattern this package needs, at the cost of the OSM API's area limit (a
bounding box of at most ~0.25 square degrees; comfortably larger than any
single DSM tile this package is meant to be run on).

Three operations live in this module:

1. :func:`download_osm_extract` -- downloads (and, by default, on-disk caches)
   the raw ``.osm`` XML for a bounding box.
2. :func:`download_streets` -- loads that extract into an ``osmnx`` graph
   (``graph_from_xml``), keeps only edges whose ``highway`` tag matches the
   requested ``network_type`` (the same road-class tables OSMnx itself uses
   for its Overpass ``network_type`` filters), and returns them as a
   projected ``geopandas.GeoDataFrame`` of LineStrings.
3. :func:`sample_points_along_lines` -- discretizes any collection of
   LineStrings into a regular sequence of points spaced ``interval`` metres
   apart, the sampling grid method A of :mod:`building_height.dtm` and
   :mod:`building_height.surroundings` evaluate the DSM at.
"""

from __future__ import annotations

import hashlib
import tempfile
from pathlib import Path

import geopandas as gpd
import numpy as np
import osmnx as ox
import requests

OSM_API_URL = "https://api.openstreetmap.org/api/0.6/map"

# Same road-class groupings OSMnx uses to build its Overpass `custom_filter`
# for each `network_type`, reproduced here to filter a locally loaded extract.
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


def download_osm_extract(bounds: gpd.GeoSeries, out_path: str | None = None, timeout: float = 120) -> str:
    """Download a raw OSM XML extract for an area via the primary OSM API (not Overpass).

    Args:
        bounds (gpd.GeoSeries): Area of interest; its WGS84 total bounds are
            sent as the ``bbox`` query parameter.
        out_path (str | None): Destination file path. If ``None``, a cached
            path in the system temp directory named from the bounding box.
        timeout (float): HTTP request timeout, in seconds.

    Returns:
        str: Path to the downloaded (or cached) ``.osm`` XML file.

    Raises:
        requests.HTTPError: If the OSM API rejects the request, most commonly
            because the bounding box exceeds the API's ~0.25 square degree limit.
    """
    minx, miny, maxx, maxy = bounds.to_crs(4326).total_bounds

    if out_path is None:
        key = f"{minx:.5f}_{miny:.5f}_{maxx:.5f}_{maxy:.5f}"
        digest = hashlib.md5(key.encode()).hexdigest()[:16]
        out_path = str(Path(tempfile.gettempdir()) / f"building_height_osm_{digest}.osm")

    out_file = Path(out_path)
    if out_file.exists() and out_file.stat().st_size > 0:
        return str(out_file)

    response = requests.get(OSM_API_URL, params={"bbox": f"{minx},{miny},{maxx},{maxy}"}, timeout=timeout, stream=True)
    response.raise_for_status()
    out_file.parent.mkdir(parents=True, exist_ok=True)
    with open(out_file, "wb") as f:
        for chunk in response.iter_content(chunk_size=1 << 16):
            f.write(chunk)

    return str(out_file)


def download_streets(
    area: gpd.GeoSeries,
    network_type: str = "drive",
    osm_extract_path: str | None = None,
) -> gpd.GeoDataFrame:
    """Build the street network intersecting an area of interest from a local OSM extract.

    Downloads (or reuses a cached) raw OSM XML extract via
    :func:`download_osm_extract`, loads it offline with
    ``osmnx.graph_from_xml``, and filters edges to those whose ``highway`` tag
    matches ``network_type``.

    Args:
        area (gpd.GeoSeries): Area of interest (only its bounds are used).
        network_type (str): One of ``{"all", "all_public", "bike", "drive",
            "drive_service", "walk"}``, mirroring OSMnx's own categories.
        osm_extract_path (str | None): Optional path to reuse/write the raw OSM
            XML extract, see :func:`download_osm_extract`.

    Returns:
        gpd.GeoDataFrame: Street edges (LineStrings) in the area's CRS if
            projected, otherwise its estimated UTM CRS.
    """
    crs = area.crs if area.crs.is_projected else area.estimate_utm_crs()
    extract_path = download_osm_extract(area, out_path=osm_extract_path)

    graph = ox.graph_from_xml(extract_path, bidirectional=False, simplify=True, retain_all=True)
    edges = ox.graph_to_gdfs(graph, nodes=False)

    allowed = _HIGHWAY_CLASSES.get(network_type)
    if allowed is not None and "highway" in edges.columns:
        def matches(value):
            """Whether an edge's ``highway`` value is in the allowed classes.

            Args:
                value (str | list[str]): The edge's ``highway`` tag(s).

            Returns:
                bool: ``True`` if any tag is allowed.
            """
            values = value if isinstance(value, list) else [value]
            return any(v in allowed for v in values)

        edges = edges[edges["highway"].apply(matches)]

    if len(edges) == 0:
        return gpd.GeoDataFrame(geometry=[], crs=crs)

    return edges.to_crs(crs)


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
