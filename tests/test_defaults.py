"""Smoke tests for building_height.defaults: every default class/value is present and typed as expected."""

from __future__ import annotations

from building_height import defaults


def test_dtm_defaults():
    assert defaults.DTM.RESOLUTION == (1.0, 1.0)
    assert isinstance(defaults.DTM.MAX_GRADIENT, float)
    assert defaults.DTM.NODATA is None


def test_exclusion_defaults():
    assert isinstance(defaults.Exclusion.BUILDING_BUFFER, float)


def test_dtm_method_specific_defaults():
    assert defaults.DTMStreets.NETWORK_TYPE == "drive"
    assert defaults.DTMStatistics.GRID_SPACING < defaults.DTMStatistics.WINDOW_SIZE
    assert defaults.DTMGlobal.SOURCE == "fabdem"
    assert defaults.DTMBuildings.INNER_BUFFER < defaults.DTMBuildings.OUTER_BUFFER


def test_height_defaults():
    assert defaults.Height.MIN_HEIGHT == 0.0
    assert isinstance(defaults.Height.HISTOGRAM_BINS, int)


def test_roof_parts_and_gradient_defaults():
    assert isinstance(defaults.RoofParts.GRADIENT_THRESHOLD_K, float)
    assert isinstance(defaults.RoofGradient.HISTOGRAM_BINS, int)


def test_surroundings_defaults():
    assert isinstance(defaults.Surroundings.SEARCH_RADIUS, float)
    assert defaults.Surroundings.NETWORK_TYPE == "drive"
