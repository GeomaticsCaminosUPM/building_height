"""Writes the pipeline's final per-building result to disk.

Same convention as this project family's other tools: a GeoPackage
(geometry preserved) plus a CSV (no geometry, easier to skim), no
interactive map for this first version, the quality summary below is a
plain markdown report instead.
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import pandas as pd


def write_outputs(result: gpd.GeoDataFrame, output_dir: Path) -> None:
    """Write the per-building result as a GeoPackage and a CSV.

    Args:
        result (gpd.GeoDataFrame): Final per-building result.
        output_dir (Path): Output directory, created if missing.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    result.to_file(output_dir / "buildings_height.gpkg", driver="GPKG")
    pd.DataFrame(result.drop(columns="geometry")).to_csv(output_dir / "buildings_height.csv", index=False)


def write_quality_report(
    result: gpd.GeoDataFrame, error_models: dict, output_dir: Path
) -> None:
    """Write a markdown quality report (``quality_report.md``).

    Args:
        result (gpd.GeoDataFrame): Final per-building fused result.
        error_models (dict): Per-source fitted error models, keyed by source name.
        output_dir (Path): Output directory, created if missing.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    lines = ["# building_height.remote quality report", ""]

    lines.append("## Source calibration")
    lines.append("")
    lines.append("| source | n reference buildings | bias (m) | stderr (m) | confidence |")
    lines.append("|---|---|---|---|---|")
    for source, model in error_models.items():
        lines.append(
            f"| {source} | {model.n_reference_buildings} | {model.bias:.2f} | "
            f"{model.stderr:.2f} | {model.confidence} |"
        )

    lines.append("")
    lines.append("## Fused result")
    lines.append("")
    n_total = len(result)
    n_estimated = int(result["height_estimate"].notna().sum())
    lines.append(f"- {n_estimated} of {n_total} buildings got a height estimate.")
    if n_estimated:
        lines.append(f"- Mean height: {result['height_estimate'].mean():.1f} m")
        lines.append(f"- Mean stderr: {result['height_stderr'].mean():.1f} m")
    lines.append("")
    lines.append("### Calibration confidence breakdown")
    lines.append("")
    counts = result["calibration_confidence"].value_counts()
    for label, count in counts.items():
        lines.append(f"- {label}: {count}")

    lines.append("")
    lines.append("### Source disagreement (Cochran's Q, DerSimonian-Laird)")
    lines.append("")
    if "sources_disagree" in result.columns:
        n_multi = int((result["n_sources_used"] >= 2).sum())
        n_disagree = int(result["sources_disagree"].sum())
        lines.append(
            f"- {n_disagree} of {n_multi} buildings with 2+ sources show real disagreement "
            f"(Cochran's Q p < {0.10:.2f}), not just sampling noise."
        )
        lines.append(
            "  For these, the reported interval already accounts for it (random-effects "
            "widening), but the fused point estimate itself may still be off if every "
            "contributing source shares the same blind spot, see README.md."
        )

    (output_dir / "quality_report.md").write_text("\n".join(lines))
