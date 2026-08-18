"""Edge-case tests for the three tile-grid formulas: poles, the
antimeridian, and the equator/prime meridian. None of these were part
of the original real-download verification (see test_tile_grids.py),
so these check the formulas do not crash or silently produce an
unfindable tile at the extremes, and document one real bug found and
fixed this way (GBA at the exact south pole, see sources/gba.py).

Real footprints at these exact extremes are not expected in practice
(no city sits at the geographic pole), but cities do exist close to the
antimeridian (Fiji, eastern Russia) and the equator/prime meridian
(Accra, Sao Tome), so those two boundaries are checked with realistic
near-boundary coordinates, not just the literal edge.
"""

from __future__ import annotations

from building_height.remote.sources.copernicus_dsm import _tile_url, _tiles_covering_bounds as cop_tiles
from building_height.remote.sources.gba import _tile_name_for_point
from building_height.remote.sources.ghsl_built_h import _tile_for_point


# --- Poles: must not crash, and must not silently produce a name/index
# that could never match a real tile. ---


def test_ghsl_north_pole_does_not_crash():
    row, col = _tile_for_point(90.0, 0.0)
    assert row == 1  # top row, no wraparound


def test_ghsl_south_pole_does_not_crash():
    row, col = _tile_for_point(-90.0, 0.0)
    assert row >= 1


def test_gba_south_pole_does_not_produce_an_invalid_latitude():
    # The real bug this test exists to pin down: lat_min used to come
    # out as -95 here, not a valid latitude, before the fix in
    # sources/gba.py::_tile_name_for_point.
    name = _tile_name_for_point(-90.0, 0.0)
    assert "s95" not in name
    assert "s90" in name


def test_gba_north_pole_does_not_crash():
    name = _tile_name_for_point(90.0, 0.0)
    assert name.startswith("e000_n90")


def test_copernicus_near_south_pole_produces_a_well_formed_url():
    url = _tile_url(-90, 0)
    assert "S90" in url
    assert "E000" in url


# --- Antimeridian: longitude wraps from +180 to -180. Each formula's
# per-point tile lookup is checked on both sides; a single footprint set
# whose own bounding box straddles the antimeridian is a known,
# separate, unhandled limitation (see README.md), not covered here. ---


def test_ghsl_antimeridian_east_and_west_sides_are_different_tiles():
    row_e, col_e = _tile_for_point(0.0, 179.9)
    row_w, col_w = _tile_for_point(0.0, -179.9)
    assert col_e == 36  # last column, not out of range
    assert col_w == 1  # first column, wrapped correctly, not negative


def test_gba_antimeridian_east_and_west_sides_are_different_tiles():
    name_e = _tile_name_for_point(0.0, 179.9)
    name_w = _tile_name_for_point(0.0, -179.9)
    assert name_e.startswith("e175")
    assert name_w.startswith("w180")


def test_copernicus_antimeridian_east_and_west_produce_different_urls():
    url_e = _tile_url(0, 179)
    url_w = _tile_url(0, -180)
    assert "E179" in url_e
    assert "W180" in url_w
    assert url_e != url_w


# --- Equator / prime meridian: a real off-by-one risk in hemisphere
# letter logic (the same bug class as the Copernicus uppercase fix), and
# in floor/ceil boundary handling. ---


def test_ghsl_equator_and_prime_meridian_do_not_crash():
    row, col = _tile_for_point(0.0, 0.0)
    assert row >= 1 and col >= 1


def test_gba_equator_and_prime_meridian_use_north_and_east_not_south_and_west():
    # At exactly 0, this project's convention (n/e for >=0, see
    # _tile_name_for_point's fmt_lon/fmt_lat) must pick a consistent
    # side, not crash or silently mix conventions.
    name = _tile_name_for_point(0.0, 0.0)
    assert name.startswith("e000_n00")


def test_copernicus_equator_and_prime_meridian_uses_north_and_east():
    url = _tile_url(0, 0)
    assert "N00" in url
    assert "E000" in url


def test_copernicus_tiles_covering_bounds_near_equator_and_meridian():
    # A small AOI straddling both lines should pick up all 4
    # surrounding integer-degree tiles, not just one.
    tiles = cop_tiles(-0.01, -0.01, 0.01, 0.01)
    assert (-1, -1) in tiles
    assert (0, 0) in tiles
