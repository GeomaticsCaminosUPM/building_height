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
        use_ghsl (bool): Whether to sample GHS-BUILT-H (JRC, about 100m grid).
        use_gba (bool): Whether to use GlobalBuildingAtlas. GBA is CC BY-NC
            4.0 (non-commercial): revisit before any commercial use, see
            sources/gba.py.
        use_copernicus_dsm (bool): Whether to download Copernicus GLO-30 and
            run it through building_height's DTM/height pipeline.
        gba_match_distance_m (float): Max distance between a decoded GBA Plus
            Code point and a footprint centroid for a trusted match (derivation
            in sources/gba.py).
        gba_min_plausible_height_m (float): Lower sanity bound for a GBA height.
        gba_max_plausible_height_m (float): Upper sanity bound for a GBA height.
        copernicus_dtm_method (str): building_height.dtm method run on the
            Copernicus DSM. ``"from_statistics"`` by default, since
            ``"from_buildings"``' 8m ring sampling produced negative heights
            at GLO-30's 30m pixel size; ``"from_buildings"`` is only right for
            a high-resolution local DSM.
        source_chunk_size (int): Footprints passed through ``_collect_sources``
            at a time, bounding peak memory (an unchunked ~85,650-row run was
            OOM-killed at ~16GB RSS). Set >= the input size to disable chunking.
        gdal_cache_max_mb (int): Cap on GDAL's raster block cache
            (``rasterio.Env(GDAL_CACHEMAX=...)``), applied at runtime during
            each source's raster work.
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
    """The CLI's on-disk configuration: one YAML file per city/run, passed
    to every subcommand with ``--config``.

    Attributes:
        footprints_path (str): Building footprint polygons for this run.
        cache_directory (str): Cache for downloaded tiles/rasters, reused
            across runs.
        output_directory (str | None): Where ``run`` writes its outputs.
            Required for ``run``, unused by ``calibrate``.
        error_models_path (str | None): Where ``calibrate`` writes the pooled
            SourceErrorModel objects and ``run`` reads them.
        reference_cities (list[dict[str, str]] | None): Local DSMs to
            calibrate against, each with ``"city"``, ``"dsm_path"`` and
            ``"footprints_path"``. Required for ``calibrate``. Bias is only
            applied once 2+ cities agree (see calibration/error_model.py).
        pipeline (PipelineConfig): PipelineConfig fields, read from the same
            YAML file's top level.
    """

    footprints_path: str
    cache_directory: str
    output_directory: str | None = None
    error_models_path: str | None = None
    reference_cities: list[dict[str, str]] | None = None
    pipeline: PipelineConfig = field(default_factory=PipelineConfig)


def load_config(path: str | Path) -> CliConfig:
    """Load a CliConfig from a YAML file.

    Any PipelineConfig field (use_ghsl, use_gba, use_copernicus_dsm,
    gba_match_distance_m, ...) may appear at the YAML file's top level,
    alongside CliConfig's own fields, e.g.::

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

    Unknown keys raise immediately rather than being silently ignored.

    Args:
        path (str | Path): Path to the YAML configuration file.

    Returns:
        CliConfig: The parsed configuration.

    Raises:
        ValueError: If the top level is not a mapping or a key is unknown.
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
