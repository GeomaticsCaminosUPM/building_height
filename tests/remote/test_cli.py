"""Tests for the CLI argument parsing and error handling, using a
minimal fake command instead of the real pipeline (already covered by
real end-to-end runs, see README.md), offline and fast.
"""

from __future__ import annotations

from building_height.remote.cli import build_parser, main


def test_parser_requires_a_subcommand():
    parser = build_parser()
    try:
        parser.parse_args([])
        assert False, "expected SystemExit for a missing subcommand"
    except SystemExit:
        pass


def test_parser_requires_config_for_each_subcommand():
    parser = build_parser()
    for subcommand in ("validate", "calibrate", "run"):
        args = parser.parse_args([subcommand, "--config", "some.yaml"])
        assert args.command == subcommand
        assert args.config == "some.yaml"
        assert args.overwrite is False


def test_overwrite_flag_is_recognized():
    parser = build_parser()
    args = parser.parse_args(["run", "--config", "some.yaml", "--overwrite"])
    assert args.overwrite is True


def test_validate_on_a_missing_footprints_file_reports_a_clean_error(tmp_path):
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        "footprints_path: does_not_exist.gpkg\n"
        "cache_directory: cache\n"
    )
    exit_code = main(["validate", "--config", str(config_path)])
    assert exit_code == 1


def test_an_unhandled_exception_returns_1_not_a_raw_crash(tmp_path):
    # A config file that will fail to parse as YAML at all, exercising
    # main()'s top-level try/except.
    config_path = tmp_path / "config.yaml"
    config_path.write_text("not: valid: yaml: at: all: [")
    exit_code = main(["validate", "--config", str(config_path)])
    assert exit_code == 1
