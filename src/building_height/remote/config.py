"""User-facing configuration.

Following this project family's own convention (see building_year and
roof_material): a single small dataclass for what a user is expected to
actually vary, everything else (URLs, thresholds, band names) stays as
a documented module-level constant next to the code that uses it.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from pathlib import Path

import yaml


@dataclass
class PipelineConfig:
    """Configuration for a building_height.remote run.

    Attributes:
        use_ghsl: Whether to sample GHS-BUILT-H (JRC, about 100m grid).
        use_gba: Whether to use GlobalBuildingAtlas. On by default: this
            project's current use is research, not a commercial product,
            so GBA's CC BY-NC 4.0 (non-commercial) license is compatible.
            Revisit this default (and check the license again) before
            this is ever used commercially, see sources/gba.py.
        use_copernicus_dsm: Whether to download Copernicus GLO-30 and run
            it through building_height's own DTM/height pipeline.
        gba_match_distance_m: Max distance between a decoded GBA Plus
            Code point and a footprint centroid for the match to be
            trusted. See sources/gba.py's module docstring for how this
            number was derived (not guessed).
        gba_min_plausible_height_m / gba_max_plausible_height_m: sanity
            bounds a GBA height must fall inside to be used at all.
        copernicus_dtm_method: which building_height.dtm method to run
            on the Copernicus DSM. "from_statistics" is the default here,
            not "from_buildings": tested directly against real Santo
            Domingo footprints, "from_buildings"' ring sampling (an 8m
            wide ring by default) falls apart at GLO-30's 30m pixel size
            and produced nonsense (negative) heights, while
            "from_statistics"' much wider sliding window handled the
            coarse resolution correctly. "from_buildings" stays the
            right default only for a genuinely high-resolution local
            DSM, see calibration/reference.py.
        source_chunk_size: how many footprints to run through
            _collect_sources (GBA/GHS-BUILT-H/Copernicus) at a time. A
            real run against an ~85,650-row footprints subset OOM-killed
            the whole machine (RSS grew to ~16GB) when every source was
            run against the entire input in one shot; chunking the
            caller's input into 1000-row batches before calling run() was
            confirmed to bring peak RSS down to ~1.4GB steady-state on
            the same dataset. This field makes that safe by default
            inside the package itself, rather than only for a caller that
            happens to chunk its own input. Tune down for a
            memory-constrained host, up (or to a number >= the input
            size) to disable chunking and match this package's old
            single-shot behaviour.
        gdal_cache_max_mb: caps GDAL's own C-level raster block cache
            (rasterio.Env(GDAL_CACHEMAX=...)) for the duration of each
            source's raster work, instead of leaving it at GDAL's default
            (a percentage of total RAM, or unbounded growth across many
            opened rasters/HTTP-streamed windows depending on GDAL
            version/build). Applied at runtime via rasterio.Env, not an
            environment variable a caller would need to set before GDAL's
            C library first loads (which this package cannot guarantee
            happens before rasterio/GDAL is imported).
    """

    use_ghsl: bool = True
    use_gba: bool = True
    use_copernicus_dsm: bool = True

    gba_match_distance_m: float = 25.0
    gba_min_plausible_height_m: float = 1.5
    gba_max_plausible_height_m: float = 100.0

    copernicus_dtm_method: str = "from_statistics"

    source_chunk_size: int = 1500
    gdal_cache_max_mb: int = 512


_PIPELINE_CONFIG_FIELD_NAMES = {f.name for f in fields(PipelineConfig)}


@dataclass
class CliConfig:
    """The CLI's on-disk configuration file, one YAML file per city/run,
    same convention as roof_material's --config: a single file a user
    edits and points every subcommand at with --config, instead of a
    long list of command-line flags.

    Attributes:
        footprints_path: building footprint polygons for this run.
        cache_directory: where downloaded tiles/rasters are cached,
            reused across repeated runs, gitignored.
        output_directory: where run's outputs are written (buildings_
            height.gpkg/csv, quality_report.md). Required for `run`,
            unused by `calibrate`.
        error_models_path: where `calibrate` writes its pooled fitted
            SourceErrorModel objects, and where `run` reads them from.
        reference_cities: one or more real local DSMs to calibrate
            against, each a mapping with "city", "dsm_path" and
            "footprints_path". Required for `calibrate`, unused by
            `run`. A bias is only ever applied by pool_across_reference_cities
            once 2+ entries here agree, see calibration/error_model.py,
            so a single entry (this project's current state) always
            calibrates variance but never bias.
        pipeline: the PipelineConfig fields (use_ghsl, use_gba, etc.),
            read from the same YAML file's top level, see load_config.
    """

    footprints_path: str
    cache_directory: str
    output_directory: str | None = None
    error_models_path: str | None = None
    reference_cities: list[dict[str, str]] | None = None
    pipeline: PipelineConfig = field(default_factory=PipelineConfig)


def load_config(path: str | Path) -> CliConfig:
    """Loads a CliConfig from a YAML file.

    Any PipelineConfig field (use_ghsl, use_gba, use_copernicus_dsm,
    gba_match_distance_m, ...) may appear at the YAML file's top level,
    alongside CliConfig's own fields, e.g.:

        footprints_path: path/to/footprints.gpkg
        cache_directory: cache
        output_directory: output/mycity
        error_models_path: cache/error_models.json
        reference_cities:
          - city: santo_domingo
            dsm_path: path/to/santo_domingo_dsm.tif
            footprints_path: path/to/santo_domingo_footprints.gpkg
        use_gba: false
        copernicus_dtm_method: from_buildings

    Unknown keys raise immediately, rather than being silently ignored
    (a typo'd field name should not fail silently, since it would
    otherwise fall back to a default without any indication the file's
    value was never actually applied).
    """
    raw = yaml.safe_load(Path(path).read_text()) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: expected a YAML mapping at the top level, got {type(raw).__name__}")

    pipeline_kwargs = {}
    cli_kwargs = {}
    cli_field_names = {f.name for f in fields(CliConfig) if f.name != "pipeline"}
    for key, value in raw.items():
        if key in _PIPELINE_CONFIG_FIELD_NAMES:
            pipeline_kwargs[key] = value
        elif key in cli_field_names:
            cli_kwargs[key] = value
        else:
            raise ValueError(
                f"{path}: unknown configuration key {key!r}. Valid CliConfig keys: "
                f"{sorted(cli_field_names)}. Valid PipelineConfig keys: "
                f"{sorted(_PIPELINE_CONFIG_FIELD_NAMES)}."
            )

    return CliConfig(pipeline=PipelineConfig(**pipeline_kwargs), **cli_kwargs)
