"""Tests for the YAML CliConfig loader."""

from __future__ import annotations

import pytest

from building_height.remote.config import load_config


def test_loads_minimal_config(tmp_path):
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        "footprints_path: footprints.gpkg\n"
        "cache_directory: cache\n"
    )
    config = load_config(config_path)
    assert config.footprints_path == "footprints.gpkg"
    assert config.cache_directory == "cache"
    assert config.output_directory is None
    assert config.pipeline.use_ghsl is True  # PipelineConfig defaults still apply


def test_pipeline_fields_are_recognized_at_top_level(tmp_path):
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        "footprints_path: footprints.gpkg\n"
        "cache_directory: cache\n"
        "use_gba: false\n"
        "gba_min_plausible_height_m: 2.5\n"
        "copernicus_dtm_method: from_buildings\n"
    )
    config = load_config(config_path)
    assert config.pipeline.use_gba is False
    assert config.pipeline.gba_min_plausible_height_m == 2.5
    assert config.pipeline.copernicus_dtm_method == "from_buildings"


def test_unknown_key_raises_immediately_not_silently_ignored(tmp_path):
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        "footprints_path: footprints.gpkg\n"
        "cache_directory: cache\n"
        "use_gbaa: true\n"  # typo, must not be silently ignored
    )
    with pytest.raises(ValueError, match="unknown configuration key"):
        load_config(config_path)


def test_all_cli_and_calibrate_fields_load_correctly(tmp_path):
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        "footprints_path: footprints.gpkg\n"
        "cache_directory: cache\n"
        "output_directory: output\n"
        "error_models_path: cache/error_models.json\n"
        "reference_cities:\n"
        "  - city: reference_city\n"
        "    dsm_path: dsm.tif\n"
        "    footprints_path: sf_footprints.gpkg\n"
    )
    config = load_config(config_path)
    assert config.output_directory == "output"
    assert config.error_models_path == "cache/error_models.json"
    assert config.reference_cities == [
        {"city": "reference_city", "dsm_path": "dsm.tif", "footprints_path": "sf_footprints.gpkg"}
    ]


def test_multiple_reference_cities_load_correctly(tmp_path):
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        "footprints_path: footprints.gpkg\n"
        "cache_directory: cache\n"
        "reference_cities:\n"
        "  - city: reference_city\n"
        "    dsm_path: sd_dsm.tif\n"
        "    footprints_path: sf_footprints.gpkg\n"
        "  - city: another_city\n"
        "    dsm_path: another_dsm.tif\n"
        "    footprints_path: another_footprints.gpkg\n"
    )
    config = load_config(config_path)
    assert len(config.reference_cities) == 2
    assert config.reference_cities[1]["city"] == "another_city"
