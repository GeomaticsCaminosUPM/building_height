"""GlobalBuildingAtlas (TUM), GBA.LoD1, per-building height access.

On by default (see config.PipelineConfig.use_gba): GBA.LoD1 is CC BY-NC
4.0 (non-commercial), confirmed from the dataset's own GitHub README.
This project's current use is research, not a commercial product, so
that license is compatible; if that ever changes, re-check the license
and this default before shipping anything built on it commercially.

This reuses, as a tested and corrected library function, a matching
approach worked out against a real neighborhood-scale case. Two real
lessons from that work are baked in here, not rediscovered by a future
user the hard way:

1. Plus Code decoding needs 10 significant digits, not 8. An 8-character
   prefix alone is a cell about 278m by 260m, not the commonly cited
   "Plus Codes are accurate to 14m" figure, which refers to the 10-digit
   code, i.e. the 2 characters right after the "+". Decoding only 8
   digits and matching against a tight radius (as a first version of
   this exact logic did) drops the true match rate from about 96% to
   about 1%, since almost every "match" then succeeds only by chance.
2. GBA.LoD1 tiles are not geographically sorted internally. Confirmed by
   probing byte offsets across a real 1.38GB tile and decoding the Plus
   Codes found there: entries are clustered only in small local batches,
   scattered with no global order. There is no cheap way to read just
   one small AOI's worth of a tile; the whole covering tile(s) must be
   downloaded and scanned.

Every osm-sourced entry (building IDs prefixed "osm" rather than
"google") is skipped: unlike a Google Plus Code, an OSM ID does not
encode a coordinate on its own, and using it would need the separate,
much larger GBA.Polygon geometry file just to find out where the
building is.
"""

from __future__ import annotations

import math
import re
import time
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import requests

from building_height.remote._logging import get_logger
from building_height.remote._retry import DEFAULT_BACKOFF_SECONDS, DEFAULT_MAX_ATTEMPTS, request_with_retry

logger = get_logger(__name__)

TILE_URL_TEMPLATE = (
    "https://huggingface.co/datasets/zhu-xlab/GBA.LoD1/resolve/main/LoD1/{continent}/{tile_name}.json"
)
TREE_API_TEMPLATE = "https://huggingface.co/api/datasets/zhu-xlab/GBA.LoD1/tree/main/LoD1/{continent}"

CONTINENTS = ("africa", "asiaeast", "asiawest", "europe", "northamerica", "oceania", "southamerica")

_PLUS_CODE_ALPHABET = "23456789CFGHJMPQRVWX"
# Each key is "google" + an 8-char Plus Code prefix + "+" + a 2-7 char
# grid-refinement suffix + an ISO3 (occasionally shorter) country code,
# all concatenated with no separators, e.g. "google75JX68VW+487MMEX"
# for a Mexico entry. The country code is generic here ([A-Z]{2,4}),
# not hardcoded to one country the way an earlier version of this exact
# logic was (hardcoded "MEX", silently wrong for every other country).
# Regex backtracking handles the case where a country code happens to
# start with characters that are themselves valid Plus Code alphabet
# letters (e.g. "CRI" for Costa Rica: C and R both appear in the
# alphabet), since only the first 2 suffix characters are ever used for
# decoding (see _decode_pluscode), so over-matching into the country
# code by a character or two is harmless either way.
_ENTRY_RE = re.compile(
    r'"google([23456789CFGHJMPQRVWX]{8})\+([23456789CFGHJMPQRVWX]{2,7})[A-Z]{2,4}"'
    r':\s*\{"height":\s*([-0-9.eE]+),\s*"var":\s*([-0-9.eE]+)\}'
)


def _decode_pluscode(prefix8: str, suffix: str) -> tuple[float, float]:
    """Decode a 10-digit Plus Code to the centre ``(lat, lon)`` of its cell.

    The centre, not the SW corner: a 10-digit cell is ~14 m, and the corner
    displaced every GBA point ~7 m south-west of its building (on Ensanche
    Quisqueya, Santo Domingo, GBA points inside a footprint rose from 44%
    to ~59% with the cell centre).

    Args:
        prefix8 (str): The 8-character Plus Code prefix.
        suffix (str): The refinement suffix; only its first 2 characters are used.

    Returns:
        tuple[float, float]: ``(lat, lon)`` of the cell centre.
    """
    code10 = prefix8 + suffix[:2]
    lat, lon = -90.0, -180.0
    lat_res, lon_res = 400.0, 400.0
    for i in range(10):
        digit = _PLUS_CODE_ALPHABET.index(code10[i])
        if i % 2 == 0:
            lat_res /= 20
            lat += digit * lat_res
        else:
            lon_res /= 20
            lon += digit * lon_res
    return lat + lat_res / 2, lon + lon_res / 2


def _tile_name_for_point(lat: float, lon: float) -> str:
    """Return the name of the 5x5 degree GBA tile containing a point.

    Args:
        lat (float): Latitude in degrees.
        lon (float): Longitude in degrees.

    Returns:
        str: Tile name, e.g. ``"w070_n20_w065_n15"``.
    """
    lon_min = math.floor(lon / 5) * 5
    lat_max = math.ceil(lat / 5) * 5
    lon_max = lon_min + 5
    lat_min = lat_max - 5
    # At exactly the south pole (lat=-90), lat_max=-90 and lat_min would
    # come out as -95, a real edge case (found by testing the poles
    # directly, not a hypothetical): -95 is not a valid latitude, and no
    # tile with that name exists. Clamped here so this never produces an
    # unfindable tile name, though a real footprint at the exact south
    # pole is not a case this package expects to see in practice.
    lat_min = max(lat_min, -90)

    def fmt_lon(v: int) -> str:
        """Format a longitude as ``e``/``w`` plus 3 digits.

        Args:
            v (int): Degrees.

        Returns:
            str: Formatted value.
        """
        return f"{'e' if v >= 0 else 'w'}{abs(v):03d}"

    def fmt_lat(v: int) -> str:
        """Format a latitude as ``n``/``s`` plus 2 digits.

        Args:
            v (int): Degrees.

        Returns:
            str: Formatted value.
        """
        return f"{'n' if v >= 0 else 's'}{abs(v):02d}"

    return f"{fmt_lon(lon_min)}_{fmt_lat(lat_max)}_{fmt_lon(lon_max)}_{fmt_lat(lat_min)}"


def _find_continent(tile_name: str, session: requests.Session) -> str | None:
    """Find which continent folder of the GBA dataset holds a tile.

    Args:
        tile_name (str): GBA tile name.
        session (requests.Session): HTTP session.

    Returns:
        str | None: Continent folder name, or ``None`` if not found.
    """
    for continent in CONTINENTS:
        try:
            resp = request_with_retry(
                lambda continent=continent: session.get(
                    TREE_API_TEMPLATE.format(continent=continent), timeout=30
                ),
                description=f"GBA continent listing for {continent}",
                ignore_status_codes=frozenset({404}),
            )
        except requests.exceptions.RequestException:
            # Already logged by request_with_retry; this continent's
            # listing could not be fetched even after retrying, move on
            # to the next one rather than failing the whole tile lookup.
            continue
        if resp.status_code != 200:
            continue
        entries = resp.json()
        if any(e["path"].endswith(f"{tile_name}.json") for e in entries):
            return continent
    return None


def _tiles_covering_bounds(minlon: float, minlat: float, maxlon: float, maxlat: float) -> set[str]:
    """Return the GBA tiles touched by a bounding box's corners.

    Args:
        minlon (float): Minimum longitude.
        minlat (float): Minimum latitude.
        maxlon (float): Maximum longitude.
        maxlat (float): Maximum latitude.

    Returns:
        set[str]: Tile names.
    """
    corners = [(minlat, minlon), (minlat, maxlon), (maxlat, minlon), (maxlat, maxlon)]
    return {_tile_name_for_point(lat, lon) for lat, lon in corners}


def _download_tile(tile_name: str, cache_dir: Path, session: requests.Session) -> Path | None:
    """Download one GBA tile (up to about 1.5GB), reusing the cache.

    Retried up to ``DEFAULT_MAX_ATTEMPTS`` times, deleting any partial file
    between attempts.

    Args:
        tile_name (str): GBA tile name.
        cache_dir (Path): Tile cache directory.
        session (requests.Session): HTTP session.

    Returns:
        Path | None: Path to the downloaded JSON, or ``None`` if the tile
            is not in any continent folder.

    Raises:
        requests.exceptions.RequestException: If every attempt fails.
    """
    dest = cache_dir / f"{tile_name}.json"
    if dest.exists():
        return dest
    continent = _find_continent(tile_name, session)
    if continent is None:
        return None
    cache_dir.mkdir(parents=True, exist_ok=True)
    url = TILE_URL_TEMPLATE.format(continent=continent, tile_name=tile_name)

    last_exc: Exception | None = None
    for attempt in range(1, DEFAULT_MAX_ATTEMPTS + 1):
        try:
            with session.get(url, stream=True, timeout=3600) as resp:
                resp.raise_for_status()
                with open(dest, "wb") as f:
                    for chunk in resp.iter_content(chunk_size=1 << 20):
                        f.write(chunk)
            return dest
        except requests.exceptions.RequestException as exc:
            last_exc = exc
            dest.unlink(missing_ok=True)
            if attempt == DEFAULT_MAX_ATTEMPTS:
                logger.warning(
                    "GBA tile %s: download failed on attempt %d/%d with %s, giving up.",
                    tile_name, attempt, DEFAULT_MAX_ATTEMPTS, type(exc).__name__,
                )
                raise
            delay = DEFAULT_BACKOFF_SECONDS * (2 ** (attempt - 1))
            logger.warning(
                "GBA tile %s: download attempt %d/%d failed with %s, retrying in %.0fs.",
                tile_name, attempt, DEFAULT_MAX_ATTEMPTS, type(exc).__name__, delay,
            )
            time.sleep(delay)
    assert last_exc is not None
    raise last_exc


def _extract_points_in_bbox(
    tile_path: Path, minlon: float, minlat: float, maxlon: float, maxlat: float
) -> list[dict]:
    """Stream a GBA tile and extract the Google-sourced points inside a bounding box.

    Args:
        tile_path (Path): Path to the GBA tile JSON.
        minlon (float): Minimum longitude.
        minlat (float): Minimum latitude.
        maxlon (float): Maximum longitude.
        maxlat (float): Maximum latitude.

    Returns:
        list[dict]: Points as ``{"lat", "lon", "height"}`` dicts.
    """
    chunk_size = 64 * 1024 * 1024
    overlap = 200
    tail = ""
    points: list[dict] = []
    with open(tile_path, "r", encoding="utf-8", errors="ignore") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            text = tail + chunk
            for m in _ENTRY_RE.finditer(text):
                lat, lon = _decode_pluscode(m.group(1), m.group(2))
                if minlat <= lat <= maxlat and minlon <= lon <= maxlon:
                    points.append({"lat": lat, "lon": lon, "height": float(m.group(3))})
            tail = text[-overlap:]
    return points


def sample_gba_height(
    footprints: gpd.GeoDataFrame,
    cache_dir: Path,
    match_distance_m: float = 25.0,
    min_plausible_height_m: float = 1.5,
    max_plausible_height_m: float = 100.0,
) -> pd.Series:
    """Match each footprint to the nearest GBA building point and return its height.

    The first use of a 5x5 degree tile downloads up to ~1.5GB, cached by
    tile name. Gate behind ``PipelineConfig.use_gba`` (CC BY-NC license).

    Args:
        footprints (gpd.GeoDataFrame): Footprints with an ``id`` column, in EPSG:4326.
        cache_dir (Path): Tile cache directory.
        match_distance_m (float): Max centroid-to-point distance for a match.
        min_plausible_height_m (float): GBA heights below this are discarded.
        max_plausible_height_m (float): GBA heights above this are discarded.

    Returns:
        pd.Series: Height in metres indexed by ``id``, NaN where unmatched.
    """
    minlon, minlat, maxlon, maxlat = footprints.total_bounds
    pad = 0.01
    tile_names = _tiles_covering_bounds(minlon - pad, minlat - pad, maxlon + pad, maxlat + pad)

    session = requests.Session()
    rows: list[dict] = []
    for tile_name in sorted(tile_names):
        tile_path = _download_tile(tile_name, cache_dir, session)
        if tile_path is None:
            continue
        rows.extend(_extract_points_in_bbox(tile_path, minlon - pad, minlat - pad, maxlon + pad, maxlat + pad))

    if not rows:
        return pd.Series(np.nan, index=footprints["id"], name="height_gba")

    from shapely.geometry import Point

    plausible = [r for r in rows if min_plausible_height_m <= r["height"] <= max_plausible_height_m]
    gba_points = gpd.GeoDataFrame(
        plausible, geometry=[Point(r["lon"], r["lat"]) for r in plausible], crs="EPSG:4326"
    )

    utm = footprints.estimate_utm_crs()
    footprints_utm = footprints[["id", "geometry"]].to_crs(utm).copy()
    footprints_utm["geometry"] = footprints_utm.geometry.centroid
    gba_points_utm = gba_points.to_crs(utm)

    joined = gpd.sjoin_nearest(
        footprints_utm, gba_points_utm, how="left", max_distance=match_distance_m, distance_col="_dist_m"
    )
    joined = joined.sort_values("_dist_m").drop_duplicates(subset="id", keep="first")

    result = pd.Series(np.nan, index=footprints["id"], dtype=float, name="height_gba")
    matched = joined[joined["height"].notna()]
    result.loc[matched["id"]] = matched["height"].to_numpy()
    return result
