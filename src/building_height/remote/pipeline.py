"""Orchestrates the full building_height.remote run.

Two entry points:

- calibrate(): runs in one or more reference cities that each have a
  real local DSM, fits a per-city SourceErrorModel for every source,
  then pools them (calibration.error_model.pool_across_reference_cities):
  a source's bias is only ever applied once 2+ reference cities agree
  on it, see that module's docstring for why (a real failure, not a
  hypothetical one, is documented there). Save the pooled result (see
  run()'s error_models_path), reuse it everywhere else.
- run(): runs in any city (with or without its own local DSM), applies
  a saved calibration, and produces the fused per-building output.

Sources are tiered, not treated as equal statistical partners run
unconditionally: GEM-15 (15 m surface model) is the most accurate one in
the areas checked, so without a calibration its value is used alone
wherever it has one (see _uncalibrated_choice). GlobalBuildingAtlas (a
real per-building estimate) covers the rest, GHS-BUILT-H is only sampled for
buildings GBA did not cover, and only if GBA's own covered buildings
suggest this is not a low-rise context GHS-BUILT-H is known to fail on
(see _should_attempt_ghsl). Copernicus GLO-30 is only read where GEM-15
has nothing, and has its own terrain-relief gate before extraction even
starts (see sources/copernicus_dsm.py).
This tiering exists because blindly fusing sources as equally-trusted
inputs, tested for real against a hillside informal-housing
neighborhood, made the result worse than GBA alone (see
calibration/error_model.py's docstring and this project's README.md for
the numbers).
"""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import Callable

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from pygeofeatures.buildings import source_heights

from building_height.remote._logging import get_logger
from building_height.remote.calibration.error_model import (
    SourceErrorModel,
    fit_error_model,
    pool_across_reference_cities,
)
from building_height.remote.calibration.fusion import fuse_dataframe
from building_height.remote.calibration.reference import run_reference_building_height
from building_height.remote.config import PipelineConfig
from building_height.remote.footprints import get_footprints, load_footprints
from building_height.remote.outputs import write_outputs, write_quality_report
from building_height.remote.quality import assess_source_yield
from building_height.remote.sources.copernicus_dsm import estimate_height_from_copernicus

logger = get_logger(__name__)

SOURCE_COLUMNS = ["height_gem15", "height_ghsl", "height_gba", "height_public_dsm"]

# GHS-BUILT-H is only attempted where GBA's own covered buildings do not
# already suggest a low-rise context: tested directly, GHS-BUILT-H's
# mean was about 10.8m in one hillside informal-housing target
# neighborhood (short housing, GBA's own covered median about 2.5m
# there) against a true height of roughly 2.5-3m, but was essentially
# unbiased in a reference city (taller, more formal stock, GBA's own
# covered median well above this threshold). A heuristic gate, not
# independently validated across many cities yet, see
# calibration/error_model.py's docstring for the same caveat applied to
# bias pooling.
GHSL_MIN_MEDIAN_HEIGHT_M = 6.0

# Below this many GBA-covered buildings, there is not enough signal to
# judge whether this is a low-rise context, so GHS-BUILT-H is attempted
# anyway (better than nothing when GBA itself barely has coverage here).
GHSL_GATE_MIN_GBA_BUILDINGS = 20


def _empty_source(footprints: gpd.GeoDataFrame, source_name: str) -> pd.Series:
    """Return an all-NaN source column indexed by footprint ``id``.

    Args:
        footprints (gpd.GeoDataFrame): Footprints with an ``id`` column.
        source_name (str): Name of the returned Series.

    Returns:
        pd.Series: All-NaN Series indexed by ``id``.
    """
    return pd.Series(np.nan, index=footprints["id"], name=source_name)


def _heights_of(source: str, footprints: gpd.GeoDataFrame, cache_dir: Path) -> pd.Series:
    """Height of one source of pygeofeatures on the footprints.

    Args:
        source (str): ``"gem15"``, ``"gba"`` or ``"ghsl"``.
        footprints (gpd.GeoDataFrame): Footprints with an ``id`` column.
        cache_dir (Path): Cache directory.

    Returns:
        pd.Series: Height in metres indexed by ``id``.
    """
    return pd.Series(source_heights(footprints, source, cache_dir), index=footprints["id"])


def _run_source_safely(
    source_name: str, footprints: gpd.GeoDataFrame, fetch: Callable[[], pd.Series]
) -> pd.Series:
    """Run one source's fetch function in isolation.

    A failure (timeout, unexpected response, anything) must not stop the
    other sources: the exception is logged and this source falls back to an
    all-NaN column. Successful results go through the same quality gate.

    Args:
        source_name (str): Source column name, e.g. ``"height_gba"``.
        footprints (gpd.GeoDataFrame): Footprints with an ``id`` column.
        fetch (Callable[[], pd.Series]): Zero-argument callable returning the
            source's per-building values indexed by ``id``.

    Returns:
        pd.Series: Values reindexed to ``footprints["id"]``, all-NaN on
            failure or insufficient yield.
    """
    try:
        values = fetch()
    except Exception:
        logger.exception(
            "%s: failed with an unhandled error, disabling this source for this run. "
            "The other sources are not affected.",
            source_name,
        )
        return _empty_source(footprints, source_name)

    values = values.reindex(footprints["id"])
    values.name = source_name
    return assess_source_yield(values, source_name)


def _should_attempt_ghsl(gba: pd.Series) -> bool:
    """Decide whether GHS-BUILT-H is worth trying, from GBA's covered buildings.

    See ``GHSL_MIN_MEDIAN_HEIGHT_M`` for the reasoning.

    Args:
        gba (pd.Series): GBA per-building heights, NaN where not covered.

    Returns:
        bool: ``False`` if enough GBA buildings exist and their median is
            below ``GHSL_MIN_MEDIAN_HEIGHT_M``, else ``True``.
    """
    covered = gba.dropna()
    if len(covered) < GHSL_GATE_MIN_GBA_BUILDINGS:
        logger.info(
            "GHS-BUILT-H gate: only %d GBA-covered building(s), not enough signal to judge "
            "this AOI's building stock, attempting GHS-BUILT-H anyway.",
            len(covered),
        )
        return True

    median_height = float(covered.median())
    if median_height < GHSL_MIN_MEDIAN_HEIGHT_M:
        logger.warning(
            "GHS-BUILT-H gate: GBA's own %d covered building(s) have a median height of "
            "%.1fm, below the %.1fm threshold this project has seen GHS-BUILT-H fail badly "
            "under (see pipeline.py's module docstring). Skipping GHS-BUILT-H for this AOI.",
            len(covered), median_height, GHSL_MIN_MEDIAN_HEIGHT_M,
        )
        return False

    logger.info(
        "GHS-BUILT-H gate: GBA's own %d covered building(s) have a median height of %.1fm, "
        "at or above the %.1fm threshold, attempting GHS-BUILT-H.",
        len(covered), median_height, GHSL_MIN_MEDIAN_HEIGHT_M,
    )
    return True


def _collect_sources(
    footprints: gpd.GeoDataFrame, cache_dir: Path, config: PipelineConfig, apply_ghsl_gate: bool = True
) -> gpd.GeoDataFrame:
    """Run every enabled source in bounded-size batches under a capped GDAL cache.

    Batches are ``config.source_chunk_size`` footprints, with GDAL's block
    cache capped at ``config.gdal_cache_max_mb``.

    Both matter for memory, and were confirmed against a real run: a
    plain call against an ~85,650-row footprints subset (no caller-side
    chunking, no GDAL cache cap -- the exact call pattern this package's
    own README/cli.py document) OOM-killed the whole machine (RSS grew
    to ~16GB, see `dmesg`/`journalctl -k`: "Out of memory: Killed
    process ... anon-rss:16220744kB"). Chunking the input into 1000-row
    batches before calling run(), plus capping GDAL_CACHEMAX, brought
    peak RSS down to ~1.4GB steady-state across dozens of chunks on the
    same dataset -- that mitigation was applied caller-side first (in a
    different project) and is folded in here so every caller gets it by
    default, not only ones that happen to chunk their own input.

    Batching happens here, not in run()/calibrate_one_city(), so both
    entry points (and any future one) get it for free, and so a single
    batch's results are merged back onto the *whole* footprints set
    exactly like the old single-shot call did: same columns, same row
    order, same dtypes, nothing observable changes for a caller.

    GEM-15 and GlobalBuildingAtlas are the exception. GEM-15 solves
    neighbouring buildings together and GlobalBuildingAtlas is read once per
    area, so they get all the footprints at once.

    Args:
        footprints (gpd.GeoDataFrame): Footprints with ``id`` and ``geometry``.
        cache_dir (Path): Root cache directory for downloaded data.
        config (PipelineConfig): Pipeline configuration.
        apply_ghsl_gate (bool): Whether to apply the GHS-BUILT-H gate.

    Returns:
        gpd.GeoDataFrame: Footprints with one column per source.
    """
    if config.use_gem15:
        with rasterio.Env(GDAL_CACHEMAX=config.gdal_cache_max_mb):
            gem15 = _run_source_safely("height_gem15", footprints, lambda: _heights_of("gem15", footprints, cache_dir))
    else:
        gem15 = _empty_source(footprints, "height_gem15")
    if config.use_gba:
        plausible = (config.gba_min_plausible_height_m, config.gba_max_plausible_height_m)
        gba = _run_source_safely(
            "height_gba", footprints,
            lambda: _heights_of("gba", footprints, cache_dir).where(lambda h: h.between(*plausible)),
        )
    else:
        gba = _empty_source(footprints, "height_gba")
    footprints = footprints.merge(gem15, left_on="id", right_index=True, how="left")
    footprints = footprints.merge(gba, left_on="id", right_index=True, how="left")

    if len(footprints) <= config.source_chunk_size:
        with rasterio.Env(GDAL_CACHEMAX=config.gdal_cache_max_mb):
            return _collect_sources_one_batch(footprints, cache_dir, config, apply_ghsl_gate)

    batches = []
    for start in range(0, len(footprints), config.source_chunk_size):
        batch = footprints.iloc[start : start + config.source_chunk_size]
        logger.info(
            "_collect_sources: batch %d-%d of %d footprints (source_chunk_size=%d)",
            start, min(start + config.source_chunk_size, len(footprints)), len(footprints),
            config.source_chunk_size,
        )
        with rasterio.Env(GDAL_CACHEMAX=config.gdal_cache_max_mb):
            batches.append(_collect_sources_one_batch(batch, cache_dir, config, apply_ghsl_gate))
    return pd.concat(batches)


def _collect_sources_one_batch(
    footprints: gpd.GeoDataFrame, cache_dir: Path, config: PipelineConfig, apply_ghsl_gate: bool = True
) -> gpd.GeoDataFrame:
    """Run GHS-BUILT-H and Copernicus against one batch, one column per source.

    Tiered, not run unconditionally: GHS-BUILT-H only
    where GBA's own results suggest it is worth trying (see
    _should_attempt_ghsl), then Copernicus, only when GEM-15 gave no
    value in the batch (it has its own terrain
    gate, see sources/copernicus_dsm.py, always applied regardless of
    apply_ghsl_gate: that gate is about avoiding a known-broken
    extraction, not a nuanced bias question, so there is nothing to
    learn by disabling it). Each source is isolated (see
    _run_source_safely): one source failing or coming back with too
    little coverage never removes the others.

    Args:
        footprints (gpd.GeoDataFrame): Footprints with ``id``, ``geometry``,
            ``height_gem15`` and ``height_gba``.
        cache_dir (Path): Root cache directory for downloaded data.
        config (PipelineConfig): Pipeline configuration.
        apply_ghsl_gate (bool): ``True`` for a normal run(); ``False`` for
            calibrate_one_city(), which samples every enabled source
            unconditionally to learn bias in as many contexts as possible.

    Returns:
        gpd.GeoDataFrame: Footprints with ``height_ghsl`` and
            ``height_public_dsm`` columns.
    """
    result = footprints.copy()

    if config.use_ghsl and (not apply_ghsl_gate or _should_attempt_ghsl(footprints["height_gba"])):
        ghsl = _run_source_safely("height_ghsl", footprints, lambda: _heights_of("ghsl", footprints, cache_dir))
    else:
        ghsl = _empty_source(footprints, "height_ghsl")
    result = result.merge(ghsl, left_on="id", right_index=True, how="left")

    def _fetch_copernicus() -> pd.Series:
        """Copernicus-derived heights.

        Returns:
            pd.Series: Heights indexed by footprint ``id``.
        """
        copernicus = estimate_height_from_copernicus(
            footprints, cache_dir / "copernicus", dtm_method=config.copernicus_dtm_method
        )
        if copernicus is None:
            return pd.Series(np.nan, index=footprints["id"])
        return copernicus.set_index("id")["building_height"]

    if config.use_copernicus_dsm and (not apply_ghsl_gate or footprints["height_gem15"].isna().all()):
        copernicus = _run_source_safely("height_public_dsm", footprints, _fetch_copernicus)
    else:
        copernicus = _empty_source(footprints, "height_public_dsm")
    result = result.merge(copernicus, left_on="id", right_index=True, how="left")

    return result


def _uncalibrated_choice(sources: pd.DataFrame) -> pd.DataFrame:
    """Leave GEM-15 alone where it has a value.

    Without error models every source weighs the same, and the average with
    a less accurate source is worse than GEM-15.

    Args:
        sources (pd.DataFrame): One column per source.

    Returns:
        pd.DataFrame: Copy with the other sources empty where GEM-15 has a value.
    """
    others = [c for c in SOURCE_COLUMNS if c != "height_gem15"]
    chosen = sources.copy()
    chosen.loc[chosen["height_gem15"].notna(), others] = np.nan
    return chosen


class ReferenceCity:
    """One reference city's inputs for calibrate(): a local DSM and its footprints.

    Args:
        city (str): City name.
        dsm_path (str | Path): Path to the local DSM.
        footprints_path (str | Path): Path to the footprints it covers.
    """

    def __init__(self, city: str, dsm_path: str | Path, footprints_path: str | Path):
        self.city = city
        self.dsm_path = dsm_path
        self.footprints_path = footprints_path


def calibrate_one_city(
    reference: ReferenceCity, cache_dir: Path, config: PipelineConfig
) -> dict[str, SourceErrorModel]:
    """Fit one SourceErrorModel per source in a single reference city.

    Not ready for fusion on its own: pool with calibrate() /
    pool_across_reference_cities.

    Args:
        reference (ReferenceCity): Reference city inputs.
        cache_dir (Path): Root cache directory for downloaded data.
        config (PipelineConfig): Pipeline configuration.

    Returns:
        dict[str, SourceErrorModel]: Per-source error models, keyed by column.
    """
    footprints = load_footprints(reference.footprints_path)
    ref_heights = run_reference_building_height(reference.dsm_path, footprints)
    sources = _collect_sources(footprints, cache_dir, config, apply_ghsl_gate=False)
    comparison = sources.merge(ref_heights, on="id", how="left")

    return {
        col: fit_error_model(comparison, col, "height_reference", reference.city) for col in SOURCE_COLUMNS
    }


def calibrate(
    reference_cities: list[ReferenceCity], cache_dir: Path, config: PipelineConfig | None = None
) -> dict[str, SourceErrorModel]:
    """Fit and pool SourceErrorModel objects across all reference cities.

    With a single reference city every source's bias is 0.0 (see
    pool_across_reference_cities): variance is still used for weighting,
    but no unvalidated single-city bias is applied.

    Args:
        reference_cities (list[ReferenceCity]): Reference cities to calibrate on.
        cache_dir (Path): Root cache directory for downloaded data.
        config (PipelineConfig | None): Pipeline configuration (default if ``None``).

    Returns:
        dict[str, SourceErrorModel]: Pooled per-source error models.
    """
    config = config or PipelineConfig()
    per_city = [calibrate_one_city(ref, cache_dir, config) for ref in reference_cities]

    pooled: dict[str, SourceErrorModel] = {}
    for col in SOURCE_COLUMNS:
        city_models = [models[col] for models in per_city]
        pooled[col] = pool_across_reference_cities(city_models)
        logger.info(
            "%s: pooled across %d reference cit%s -> confidence=%s bias=%.2fm stderr=%.2fm",
            col,
            len(city_models),
            "y" if len(city_models) == 1 else "ies",
            pooled[col].confidence,
            pooled[col].bias,
            pooled[col].stderr,
        )
    return pooled


def save_error_models(models: dict[str, SourceErrorModel], path: Path) -> None:
    """Save error models as JSON.

    Args:
        models (dict[str, SourceErrorModel]): Per-source error models.
        path (Path): Output JSON path.
    """
    path.write_text(json.dumps({k: asdict(v) for k, v in models.items()}, indent=2, default=list))


def load_error_models(path: Path) -> dict[str, SourceErrorModel]:
    """Load error models saved by save_error_models().

    Args:
        path (Path): JSON file path.

    Returns:
        dict[str, SourceErrorModel]: Per-source error models.
    """
    raw = json.loads(path.read_text())
    return {k: SourceErrorModel(**{**v, "reference_cities": tuple(v["reference_cities"])}) for k, v in raw.items()}


def run(
    footprints_path: str | Path | gpd.GeoDataFrame | None = None,
    output_dir: Path | None = None,
    cache_dir: Path | None = None,
    error_models: dict[str, SourceErrorModel] | None = None,
    config: PipelineConfig | None = None,
    aoi=None,
) -> gpd.GeoDataFrame:
    """Run the full pipeline, downloading footprints for ``aoi`` if none are given.

    Writes ``buildings_height.gpkg``/``.csv`` and ``quality_report.md`` to
    ``output_dir`` when it is given.

    Args:
        footprints_path: Footprint layer (path or GeoDataFrame). ``None``
            downloads them for ``aoi`` with pygeofeatures.
        output_dir: Output directory (``None`` skips writing).
        cache_dir: Root cache directory for downloaded data (default ``.cache``).
        error_models: Calibrated per-source models. ``None`` takes GEM-15
            alone where it has a value and the other sources elsewhere, with
            an assumed uncertainty and no bias correction.
        config: Pipeline configuration (default if ``None``).
        aoi: Area of interest for the footprint download.

    Returns:
        gpd.GeoDataFrame: Footprints (user columns such as ``photo_height`` are kept) with
            per-source and fused height columns.
    """
    config = config or PipelineConfig()
    cache_dir = Path(cache_dir or ".cache")
    footprints = get_footprints(footprints_path, aoi, cache_dir / "footprints", keep_columns=True)

    sources = _collect_sources(footprints, cache_dir, config)
    fused = fuse_dataframe(sources if error_models else _uncalibrated_choice(sources), SOURCE_COLUMNS, error_models or {})

    result = footprints.merge(sources[["id"] + SOURCE_COLUMNS], on="id").merge(fused, on="id")

    if output_dir is not None:
        write_outputs(result, Path(output_dir))
        write_quality_report(result, error_models or {}, Path(output_dir))
    return result
