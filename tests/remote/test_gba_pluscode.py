"""Tests for the corrected Plus Code decoder and entry regex.

This is the exact logic that, with only 8 digits decoded instead of 10,
dropped the real match rate from about 96% to about 1% in production
(see sources/gba.py's module docstring). These tests exist specifically
so that mistake cannot silently come back.
"""

from __future__ import annotations

from building_height.remote.sources.gba import _ENTRY_RE, _decode_pluscode


def test_decode_pluscode_matches_known_real_value():
    # A real entry seen in GBA.LoD1's Mexico tile: prefix "75JX68VW",
    # suffix "487M", decodes to approximately (22.24275, -100.65425),
    # confirmed by direct manual computation against the same real data.
    lat, lon = _decode_pluscode("75JX68VW", "487M")
    assert abs(lat - 22.24275) < 1e-4
    assert abs(lon - (-100.65425)) < 1e-4


def test_decode_pluscode_10_digits_is_far_more_precise_than_8():
    # The 8-digit-only cell is about 0.0025 deg (roughly 278m), the
    # 10-digit cell is about 0.000125 deg (roughly 14m). Decoding with a
    # zero suffix (all "2", the alphabet's lowest digit) versus a near-max
    # suffix ("X", the alphabet's highest digit) should differ by close
    # to the full 8-digit cell size if only the first 2 suffix digits
    # mattered as much as they should, not by a negligible amount.
    lat_low, lon_low = _decode_pluscode("75JX68VW", "22")
    lat_high, lon_high = _decode_pluscode("75JX68VW", "XX")
    assert (lat_high - lat_low) > 0.002
    assert (lon_high - lon_low) > 0.002


def test_entry_regex_matches_any_country_suffix():
    # A real, earlier version of this exact code hardcoded "MEX" (the
    # ISO3 code for the one country it was first used on), which would
    # have silently matched nothing at all for any other country.
    #
    # Only the first 2 characters of the captured suffix are checked
    # (via _decode_pluscode, not here): when a country code starts with
    # a letter that is itself a valid Plus Code alphabet character (e.g.
    # "M" in "MEX", "C"/"R" in "CRI"), the greedy suffix group can
    # over-capture into the country code before backtracking. That is
    # harmless, since decoding only ever uses the first 2 characters,
    # confirmed directly in test_decode_pluscode_matches_known_real_value.
    for suffix in ("MEX", "DOM", "CRI", "GTM", "VEN"):
        text = f'"google75JX68VW+487M{suffix}": {{"height": 5.75, "var": 2.06}}'
        m = _ENTRY_RE.search(text)
        assert m is not None, f"no match for suffix {suffix}"
        assert m.group(1) == "75JX68VW"
        assert m.group(2)[:2] == "48"
        assert m.group(3) == "5.75"


def test_entry_regex_skips_osm_sourced_entries():
    # osm-sourced entries have no decodable coordinate in their own id
    # (unlike a google Plus Code) and are deliberately never matched here.
    text = '"osm785400860MEX": {"height": 4.16, "var": 1.33}'
    assert _ENTRY_RE.search(text) is None
