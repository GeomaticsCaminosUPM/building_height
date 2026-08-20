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
unconditionally: GlobalBuildingAtlas (a real per-building measurement)
is tried first wherever enabled, GHS-BUILT-H is only sampled for
buildings GBA did not cover, and only if GBA's own covered buildings
suggest this is not a low-rise context GHS-BUILT-H is known to fail on
(see _should_attempt_ghsl). Copernicus GLO-30 has its own terrain-relief
gate before extraction even starts (see sources/copernicus_dsm.py).
This tiering exists because blindly fusing all three as equally-trusted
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

from building_height.remote._logging import get_logger
from building_height.remote.calibration.error_model import (
    SourceErrorModel,
    fit_error_model,
    pool_across_reference_cities,
)
from building_height.remote.calibration.fusion import fuse_dataframe
from building_height.remote.calibration.reference import run_reference_building_height
from building_height.remote.config import PipelineConfig
from building_height.remote.footprints import load_footprints
from building_height.remote.outputs import write_outputs, write_quality_report
from building_height.remote.quality import assess_source_yield
from building_height.remote.sources.copernicus_dsm import estimate_height_from_copernicus
from building_height.remote.sources.gba import sample_gba_height
from building_height.remote.sources.ghsl_built_h import sample_ghsl_height

logger = get_logger(__name__)

SOURCE_COLUMNS = ["height_ghsl", "height_gba", "height_public_dsm"]

# GHS-BUILT-H is only attempted where GBA's own covered buildings do not
# already suggest a low-rise context: tested directly, GHS-BUILT-H's
# mean was about 10.8m in one hillside informal-housing target
# neighborhood (short housing, GBA's own covered median about 2.5m
# there) against a true height of roughly 2.5-3m, but was essentially
# unbiased in Santo Domingo (taller, more formal stock, GBA's own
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
    return pd.Series(np.nan, index=footprints["id"], name=source_name)


def _run_source_safely(
    source_name: str, footprints: gpd.GeoDataFrame, fetch: Callable[[], pd.Series]
) -> pd.Series:
    """Runs one source's fetch function in isolation: a failure here
    (a network timeout, an unexpected server response, anything) must
    not stop the other two sources from being tried. Logs the full
    exception (so a real bug is still visible and debuggable) and falls
    back to an all-NaN column for just this source, then applies the
    same quality gate a normally-succeeding source goes through.

    A single failing source used to crash the entire pipeline run
    before this wrapper existed, losing whatever the other sources
    would have produced too. That is the exact failure mode this
    function exists to remove.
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
    """Decides whether GHS-BUILT-H is even worth trying, using GBA's own
    covered buildings as a cheap, real, local signal about this AOI's
    building stock, instead of always running GHS-BUILT-H unconditionally.
    See this module's GHSL_MIN_MEDIAN_HEIGHT_M for the reasoning."""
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
    """Runs every enabled source against the footprint set in bounded-size
    batches (config.source_chunk_size), under a capped GDAL raster block
    cache (config.gdal_cache_max_mb), instead of against the whole input
    at once.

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
    """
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
    """Runs every enabled source against one batch of footprints, keeping
    each as its own column, never silently averaged together here.
    Tiered, not run unconditionally: GBA first, then GHS-BUILT-H only
    where GBA's own results suggest it is worth trying (see
    _should_attempt_ghsl), then Copernicus (which has its own terrain
    gate, see sources/copernicus_dsm.py, always applied regardless of
    apply_ghsl_gate: that gate is about avoiding a known-broken
    extraction, not a nuanced bias question, so there is nothing to
    learn by disabling it). Each source is isolated (see
    _run_source_safely): one source failing or coming back with too
    little coverage never removes the others.

    apply_ghsl_gate: True for a normal run() on a city with no ground
    truth, where the gate's job is to avoid wasting time on a source
    likely to be unreliable here. False for calibrate_one_city(): a
    reference city is exactly where this project wants to learn a
    source's real bias in as many contexts as possible, including
    borderline ones the gate would otherwise skip, so calibration always
    samples every enabled source unconditionally.
    """
    result = footprints.copy()

    if config.use_gba:
        gba = _run_source_safely(
            "height_gba",
            footprints,
            lambda: sample_gba_height(
                footprints,
                cache_dir / "gba",
                match_distance_m=config.gba_match_distance_m,
                min_plausible_height_m=config.gba_min_plausible_height_m,
                max_plausible_height_m=config.gba_max_plausible_height_m,
            ),
        )
    else:
        gba = _empty_source(footprints, "height_gba")
    result = result.merge(gba, left_on="id", right_index=True, how="left")

    if config.use_ghsl and (not apply_ghsl_gate or _should_attempt_ghsl(gba)):
        ghsl = _run_source_safely(
            "height_ghsl", footprints, lambda: sample_ghsl_height(footprints, cache_dir / "ghsl")
        )
    else:
        ghsl = _empty_source(footprints, "height_ghsl")
    result = result.merge(ghsl, left_on="id", right_index=True, how="left")

    def _fetch_copernicus() -> pd.Series:
        copernicus = estimate_height_from_copernicus(
            footprints, cache_dir / "copernicus", dtm_method=config.copernicus_dtm_method
        )
        if copernicus is None:
            return pd.Series(np.nan, index=footprints["id"])
        return copernicus.set_index("id")["building_height"]

    if config.use_copernicus_dsm:
        copernicus = _run_source_safely("height_public_dsm", footprints, _fetch_copernicus)
    else:
        copernicus = _empty_source(footprints, "height_public_dsm")
    result = result.merge(copernicus, left_on="id", right_index=True, how="left")

    return result


class ReferenceCity:
    """One reference city's inputs for calibrate(): a real local DSM and
    the footprints it covers."""

    def __init__(self, city: str, dsm_path: str | Path, footprints_path: str | Path):
        self.city = city
        self.dsm_path = dsm_path
        self.footprints_path = footprints_path


def calibrate_one_city(
    reference: ReferenceCity, cache_dir: Path, config: PipelineConfig
) -> dict[str, SourceErrorModel]:
    """Fits one SourceErrorModel per enabled source, in a single
    reference city. Not ready to use in fusion.py on its own, see
    calibrate() and pool_across_reference_cities: this is deliberately
    just one city's measurement."""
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
    """Fits and pools SourceErrorModel objects across every given
    reference city. With a single reference city (this project's
    current state), every source's bias comes back at 0.0 (see
    pool_across_reference_cities): real variance is still used for
    fusion weighting, but no unvalidated single-city bias is applied.
    Add more structurally different reference cities over time to
    actually validate (or reject) a bias, not just to have more data.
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
    path.write_text(json.dumps({k: asdict(v) for k, v in models.items()}, indent=2, default=list))


def load_error_models(path: Path) -> dict[str, SourceErrorModel]:
    raw = json.loads(path.read_text())
    return {k: SourceErrorModel(**{**v, "reference_cities": tuple(v["reference_cities"])}) for k, v in raw.items()}


def run(
    footprints_path: str | Path,
    output_dir: Path,
    cache_dir: Path,
    error_models: dict[str, SourceErrorModel],
    config: PipelineConfig | None = None,
) -> gpd.GeoDataFrame:
    """Runs the full pipeline for a city, with a previously calibrated
    error model applied (see calibrate() and save_error_models()).
    Writes buildings_height.gpkg/csv and quality_report.md to
    output_dir, and returns the fused result."""
    config = config or PipelineConfig()
    footprints = load_footprints(footprints_path)

    sources = _collect_sources(footprints, cache_dir, config)
    fused = fuse_dataframe(sources, SOURCE_COLUMNS, error_models)

    result = footprints.merge(sources[["id"] + SOURCE_COLUMNS], on="id").merge(fused, on="id")

    write_outputs(result, output_dir)
    write_quality_report(result, error_models, output_dir)
    return result
