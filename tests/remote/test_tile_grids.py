"""Tests for the two public raster sources' tile-name/grid math, both
verified against real, live downloads before being written as formulas
here (see each module's docstring for how). These tests pin that
verification down so it cannot silently drift.
"""

from __future__ import annotations

from building_height.remote.sources.copernicus_dsm import _tile_url, _tiles_covering_bounds as cop_tiles
from building_height.remote.sources.gba import _tile_name_for_point
from building_height.remote.sources.ghsl_built_h import _tile_for_point


def test_ghsl_tile_for_santo_domingo():
    # Confirmed against a real download: Santo Domingo (18.46, -69.94)
    # is covered by tile R8_C12.
    assert _tile_for_point(18.46, -69.94) == (8, 12)


def test_ghsl_tile_for_western_europe_reference_point():
    # Confirmed against a real download: (55, 5), inside tile R4_C19,
    # is the point used to first derive this grid's row/col formula.
    assert _tile_for_point(55.0, 5.0) == (4, 19)


def test_copernicus_tile_url_uses_uppercase_hemisphere_letters():
    # A real bug: an earlier version used lowercase n/s/e/w, which
    # silently 404s against the real (case-sensitive) S3 bucket.
    url = _tile_url(18, -70)
    assert "N18" in url
    assert "W070" in url
    assert "n18" not in url
    assert "w070" not in url


def test_copernicus_tiles_covering_santo_domingo():
    tiles = cop_tiles(-69.97, 18.43, -69.91, 18.49)
    assert (18, -70) in tiles


def test_gba_tile_name_for_mexico_reference_point():
    # Confirmed against a real download: the tile actually used to
    # source a real hillside target neighborhood's building heights.
    assert _tile_name_for_point(20.76, -103.36) == "w105_n25_w100_n20"


def test_gba_tile_name_for_santo_domingo():
    # Confirmed against a real listing: this tile exists under
    # LoD1/northamerica/.
    assert _tile_name_for_point(18.46, -69.94) == "w070_n20_w065_n15"


def test_gba_tile_name_eastern_hemisphere():
    assert _tile_name_for_point(47.0, 3.0) == "e000_n50_e005_n45"
