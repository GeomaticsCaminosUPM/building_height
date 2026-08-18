"""Command line interface for building_height.remote.

Subcommands: validate, calibrate, run. Same shape as roof_material's
and building_year's CLIs (a single --config YAML file per invocation,
staged subcommands, a top-level try/except that logs the real exception
instead of dumping a raw traceback at a user), so a user of this
project family gets the same tool shape they already know.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from building_height.remote.config import CliConfig, load_config
from building_height.remote.footprints import load_footprints
from building_height.remote._logging import get_logger
from building_height.remote.pipeline import ReferenceCity
from building_height.remote.pipeline import calibrate as _calibrate
from building_height.remote.pipeline import load_error_models, run as _run, save_error_models

logger = get_logger(__name__)


def _require(config: CliConfig, field_name: str, subcommand: str):
    value = getattr(config, field_name)
    if value is None:
        raise ValueError(f"'{field_name}' is required in the config file for '{subcommand}', but was not set.")
    return value


def _cmd_validate(args: argparse.Namespace) -> int:
    """Fast sanity check before an expensive real run: the config
    parses, the footprints file exists and loads, and (for calibrate)
    the reference DSM file exists. Does not download anything or touch
    the network."""
    config = load_config(args.config)
    logger.info("config loaded from %s", args.config)

    footprints_path = Path(config.footprints_path)
    if not footprints_path.exists():
        logger.error("footprints_path does not exist: %s", footprints_path)
        return 1
    footprints = load_footprints(footprints_path)
    logger.info("footprints: %d buildings loaded from %s", len(footprints), footprints_path)

    if config.reference_cities:
        for entry in config.reference_cities:
            dsm_path = Path(entry["dsm_path"])
            if not dsm_path.exists():
                logger.error("reference city '%s': dsm_path does not exist: %s", entry.get("city"), dsm_path)
                return 1
            logger.info("reference city '%s': DSM found at %s", entry.get("city"), dsm_path)

    logger.info(
        "sources enabled: ghsl=%s gba=%s copernicus_dsm=%s",
        config.pipeline.use_ghsl, config.pipeline.use_gba, config.pipeline.use_copernicus_dsm,
    )
    logger.info("validate: OK")
    return 0


def _cmd_calibrate(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    reference_entries = _require(config, "reference_cities", "calibrate")
    error_models_path = Path(_require(config, "error_models_path", "calibrate"))

    if error_models_path.exists() and not args.overwrite:
        logger.info(
            "reusing existing error models at %s (pass --overwrite to recalibrate)", error_models_path
        )
        return 0

    reference_cities = [
        ReferenceCity(city=e["city"], dsm_path=e["dsm_path"], footprints_path=e["footprints_path"])
        for e in reference_entries
    ]
    logger.info(
        "calibrating against %d reference cit%s: %s",
        len(reference_cities),
        "y" if len(reference_cities) == 1 else "ies",
        ", ".join(r.city for r in reference_cities),
    )
    models = _calibrate(
        reference_cities=reference_cities,
        cache_dir=Path(config.cache_directory),
        config=config.pipeline,
    )
    for source, model in models.items():
        logger.info(
            "%s: n=%d bias=%.2fm stderr=%.2fm confidence=%s",
            source, model.n_reference_buildings, model.bias, model.stderr, model.confidence,
        )

    error_models_path.parent.mkdir(parents=True, exist_ok=True)
    save_error_models(models, error_models_path)
    logger.info("wrote error models to %s", error_models_path)
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    output_dir = Path(_require(config, "output_directory", "run"))
    error_models_path = Path(_require(config, "error_models_path", "run"))

    if not error_models_path.exists():
        raise FileNotFoundError(
            f"{error_models_path} not found, run 'calibrate' first (see this config's error_models_path)."
        )

    output_file = output_dir / "buildings_height.gpkg"
    if output_file.exists() and not args.overwrite:
        logger.info("reusing existing output at %s (pass --overwrite to rerun)", output_file)
        return 0

    error_models = load_error_models(error_models_path)
    result = _run(
        footprints_path=config.footprints_path,
        output_dir=output_dir,
        cache_dir=Path(config.cache_directory),
        error_models=error_models,
        config=config.pipeline,
    )
    n_estimated = int(result["height_estimate"].notna().sum())
    logger.info("run: %d of %d buildings got a height estimate, written to %s", n_estimated, len(result), output_dir)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="building_height.remote.cli")
    subparsers = parser.add_subparsers(dest="command", required=True)

    commands = {
        "validate": _cmd_validate,
        "calibrate": _cmd_calibrate,
        "run": _cmd_run,
    }
    for name, handler in commands.items():
        sub = subparsers.add_parser(name)
        sub.add_argument("--config", required=True, help="Path to the YAML configuration file")
        sub.add_argument(
            "--overwrite", action="store_true",
            help="Force recomputation even if a previous result already exists (validate ignores this)",
        )
        sub.set_defaults(func=handler)

    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point.

    Args:
        argv: Optional argument list (defaults to sys.argv[1:]).

    Returns:
        Process exit code: 0 on success, 1 on any failure (the real
        exception is always logged first, not just swallowed into an
        exit code with no explanation).
    """
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except Exception:
        logger.exception("command '%s' failed", args.command)
        return 1


if __name__ == "__main__":
    sys.exit(main())
