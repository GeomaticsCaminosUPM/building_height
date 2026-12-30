"""Charts and map of height estimates of the same buildings against a reference."""

from __future__ import annotations

from collections.abc import Hashable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

import fancymaps as fm
import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
import shapely
from rasterio.warp import transform as warp_points

if TYPE_CHECKING:
    from matplotlib.axes import Axes
    from matplotlib.figure import Figure

FEW_BUILDINGS = 50
"""Estimates with fewer buildings than this are drawn hollow."""

_ERROR_LIMIT = 10.0
_GREY = "#8a8f98"
_UNKNOWN = "#cfd3d9"


def _name(column: Hashable) -> str:
    """Text of a column. The names of a tuple are joined."""
    return ", ".join(map(str, column)) if isinstance(column, tuple) else str(column)


def _colors(names: Sequence[str], colors: Mapping[str, str] | None) -> dict[str, str]:
    """One colour per name, the given ones first."""
    given = dict(colors or {})
    free = [c for c in fm.SAFE_COLORS if c not in given.values()]
    return {n: given.get(n) or free[i % len(free)] for i, n in enumerate(names)}


def error_dots(
    errors: pd.DataFrame,
    measures: Mapping[str, str] | None = None,
    colors: Mapping[str, str] | None = None,
) -> Figure:
    """Rank of the estimates, one panel per measure and one row per estimate.

    Args:
        errors (pd.DataFrame): Result of :func:`building_height.validation.height_errors`.
        measures (Mapping[str, str] | None): ``{column of errors: title}``. The rows are sorted by the first.
            The default is the mean absolute error, the share within tolerance and the rank correlation.
        colors (Mapping[str, str] | None): Colour per estimate.

    Returns:
        Figure: Hollow dots have fewer than :data:`FEW_BUILDINGS` buildings.
    """
    import matplotlib.pyplot as plt

    measures = dict(measures or {"mae": "Mean absolute error (m)", "within": "Share within 3 m", "spearman": "Rank correlation"})
    table = errors.sort_values(next(iter(measures)), ascending=False)
    names = [_name(c) for c in table.index]
    paint = _colors([_name(c) for c in errors.index], colors)
    fig, axes = plt.subplots(1, len(measures), figsize=(3.2 + 2.6 * len(measures), 0.9 + 0.38 * len(table)), sharey=True, layout="constrained", squeeze=False)
    for ax, (measure, title) in zip(axes[0], measures.items()):
        top = max(float(table[measure].max()), 0.1) * 1.22
        for row, (name, value, n) in enumerate(zip(names, table[measure], table["n"])):
            ax.hlines(row, 0, value, color="#dfe3e8", linewidth=2, zorder=1)
            ax.scatter(value, row, s=60, zorder=2, linewidths=1.8, edgecolors=paint[name], facecolors=paint[name] if n >= FEW_BUILDINGS else "white")
            ax.annotate(f"{value:.2f}" if abs(value) < 1 else f"{value:.1f}", (value, row), xytext=(8, 0), textcoords="offset points", va="center", fontsize=9, color="#333333")
        ax.set(xlim=(min(0.0, float(table[measure].min()) * 1.1), top))
        ax.set_title(title, fontsize=10, loc="left")
        ax.set_yticks(range(len(table)), [f"{name}  (n = {n:,.0f})" for name, n in zip(names, table["n"])])
        ax.tick_params(length=0)
        ax.xaxis.set_visible(False)
        ax.spines[:].set_visible(False)
    return fig


def ground_dots(
    errors: pd.DataFrame,
    datasets: pd.DataFrame | None = None,
    value: str = "mae",
    label: str = "Mean absolute error (m)",
    colors: Mapping[str, str] | None = None,
    ax: Axes | None = None,
) -> Axes:
    """Error of every ground with every surface, against datasets that need no ground.

    Args:
        errors (pd.DataFrame): Result of :func:`building_height.validation.height_errors` for heights with ``(surface, ground)`` columns.
        datasets (pd.DataFrame | None): The same for building datasets. Each is a vertical line.
        value (str): Column to show.
        label (str): Text of the axis.
        colors (Mapping[str, str] | None): Colour per surface and dataset.
        ax (Axes | None): Axes to draw on. ``None`` makes a new figure.

    Returns:
        Axes: One row per ground, the best at the top, and one dot per surface.
    """
    import matplotlib.pyplot as plt

    index = pd.MultiIndex.from_tuples(errors.index)
    surfaces = list(index.get_level_values(0).unique())
    table = pd.Series(errors[value].to_numpy(float), index=index).unstack(0)[surfaces]
    table = table.loc[table[surfaces[0]].sort_values(ascending=False).index]
    datasets = datasets if datasets is not None else errors.iloc[:0]
    paint = _colors([*surfaces, *map(_name, datasets.index)], colors)
    if ax is None:
        _, ax = plt.subplots(figsize=(8.5, 1.3 + 0.3 * len(table)), layout="constrained")
    for row in range(len(table)):
        ax.axhline(row, color="#eceff2", linewidth=1, zorder=0)
    for surface in surfaces:
        ax.scatter(table[surface], range(len(table)), s=55, color=paint[surface], label=surface, zorder=3)
    for name, row in datasets.iterrows():
        few = row["n"] < FEW_BUILDINGS
        ax.axvline(row[value], color=paint[_name(name)], linewidth=1.6, linestyle=":" if few else "--", zorder=1, label=f"{_name(name)} (n = {row['n']:,.0f})")
    ax.set_yticks(range(len(table)), table.index)
    ax.set(xlabel=label, xlim=(0, None))
    ax.tick_params(length=0)
    ax.spines[["left", "top", "right"]].set_visible(False)
    ax.legend(frameon=False, fontsize=9, loc="center left", bbox_to_anchor=(1.0, 0.5))
    return ax


def same_buildings_dots(
    heights: pd.DataFrame,
    reference: pd.Series,
    datasets: Sequence[Hashable],
    colors: Mapping[str, str] | None = None,
    ax: Axes | None = None,
) -> Axes:
    """Every estimate on exactly the buildings that each dataset covers.

    A dataset with few buildings cannot be compared with the average of another over the whole area.

    Args:
        heights (pd.DataFrame): Heights in metres, one column per estimate.
        reference (pd.Series): Reference height in metres, on the same index.
        datasets (Sequence[Hashable]): Columns of ``heights``, one row of the chart each. A row has the
            buildings with a value in the dataset and in every column that is not a dataset.
        colors (Mapping[str, str] | None): Colour per estimate.
        ax (Axes | None): Axes to draw on. ``None`` makes a new figure.

    Returns:
        Axes: Mean absolute error in metres. The dataset of the row is the large dot, the others are the small ones.
    """
    import matplotlib.pyplot as plt

    names = {c: _name(c) for c in heights.columns}
    paint = _colors(list(names.values()), colors)
    if ax is None:
        _, ax = plt.subplots(figsize=(8.5, 1.2 + 0.5 * len(datasets)), layout="constrained")
    ticks, others = [], [c for c in heights.columns if c not in datasets]
    for row, dataset in enumerate(reversed(datasets)):
        known = heights[[dataset, *others]].notna().all(axis=1) & reference.notna()
        ticks.append(f"{names[dataset]}  (n = {known.sum():,})")
        ax.axhline(row, color="#eceff2", linewidth=1, zorder=0)
        for column in [*others, dataset]:
            name, error = names[column], (heights.loc[known, column] - reference[known]).abs()
            ax.scatter(error.mean(), row, s=130 if column == dataset else 45, color=paint[name], label=name, zorder=3, edgecolors="white", linewidths=0.8)
    handles = dict(zip(*reversed(ax.get_legend_handles_labels())))
    ax.legend(handles.values(), handles.keys(), frameon=False, fontsize=9, loc="center left", bbox_to_anchor=(1.0, 0.5))
    ax.set_yticks(range(len(ticks)), ticks)
    ax.set(xlabel="Mean absolute error on the buildings of the dataset (m)", xlim=(0, None), ylim=(-0.6, len(ticks) - 0.4))
    ax.tick_params(length=0)
    ax.spines[["left", "top", "right"]].set_visible(False)
    return ax


def height_scatter(
    heights: pd.DataFrame,
    reference: pd.Series,
    label: str = "Reference height (m)",
    colors: Mapping[str, str] | None = None,
    columns: int = 3,
) -> Figure:
    """Every estimate against the reference, one panel each.

    Args:
        heights (pd.DataFrame): Heights in metres, one column per estimate.
        reference (pd.Series): Reference height in metres, on the same index.
        label (str): Text of the horizontal axis.
        colors (Mapping[str, str] | None): Colour per estimate.
        columns (int): Panels per row.

    Returns:
        Figure: The line is where both are equal. Each title has the number of buildings.
    """
    import matplotlib.pyplot as plt

    names = [_name(c) for c in heights.columns]
    paint = _colors(names, colors)
    top = float(np.nanpercentile(np.r_[reference.to_numpy(float), heights.to_numpy(float).ravel()], 99.5)) * 1.05
    rows = -(-len(names) // columns)
    fig, axes = plt.subplots(rows, columns, figsize=(3.1 * columns, 2.9 * rows), sharex=True, sharey=True, layout="constrained", squeeze=False)
    for ax in axes.flat[len(names):]:
        ax.set_visible(False)
    for ax, name, column in zip(axes.flat, names, heights.columns):
        known = heights[column].notna() & reference.notna()
        few = known.sum() < FEW_BUILDINGS
        ax.plot([0, top], [0, top], color=_GREY, linewidth=1, zorder=1)
        ax.scatter(reference[known], heights.loc[known, column], s=26 if few else 10, color=paint[name], alpha=0.9 if few else 0.3, linewidths=0)
        ax.set(xlim=(0, top), ylim=(0, top), aspect="equal")
        ax.set_title(f"{name}  (n = {known.sum():,})", fontsize=10, loc="left")
        ax.tick_params(labelbottom=True)
    fig.supxlabel(label, fontsize=10)
    fig.supylabel("Estimated height (m)", fontsize=10)
    return fig


def _sample(path: str | Path, x: np.ndarray, y: np.ndarray, crs: object) -> np.ndarray:
    """Values of a raster at points, NaN outside and where it has no data."""
    with rasterio.open(path) as src:
        points = np.column_stack(warp_points(crs, src.crs, x, y))
        values = np.ma.vstack(list(src.sample(points, indexes=1, masked=True))).astype(float).filled(np.nan).ravel()
        inside = (points[:, 0] >= src.bounds.left) & (points[:, 0] <= src.bounds.right) & (points[:, 1] >= src.bounds.bottom) & (points[:, 1] <= src.bounds.top)
    return np.where(inside, values, np.nan)


def height_profile(
    line: gpd.GeoSeries,
    surfaces: Mapping[str, tuple[str | Path, str | Path]],
    footprints: gpd.GeoDataFrame | None = None,
    heights: pd.DataFrame | None = None,
    colors: Mapping[str, str] | None = None,
    step: float = 0.5,
    ax: Axes | None = None,
) -> Axes:
    """Height above the ground along a line, as each source sees it.

    Args:
        line (gpd.GeoSeries): One line, in a projected CRS.
        surfaces (Mapping[str, tuple[str | Path, str | Path]]): ``{name: (surface raster, ground raster)}``. The first is filled.
        footprints (gpd.GeoDataFrame | None): Buildings, for sources with one height per building.
        heights (pd.DataFrame | None): Those heights, one column per source, on the index of ``footprints``.
        colors (Mapping[str, str] | None): Colour per source.
        step (float): Distance between samples in metres.
        ax (Axes | None): Axes to draw on. ``None`` makes a new figure.

    Returns:
        Axes: Distance along the line against height.
    """
    import matplotlib.pyplot as plt

    path = line.iloc[0]
    distance = np.arange(0, path.length, step)
    points = shapely.line_interpolate_point(path, distance)
    x, y = shapely.get_x(points), shapely.get_y(points)
    heights = heights if heights is not None else pd.DataFrame()
    paint = _colors([*surfaces, *map(_name, heights.columns)], colors)
    if ax is None:
        _, ax = plt.subplots(figsize=(10, 3.2), layout="constrained")
    for i, (name, (surface, ground)) in enumerate(surfaces.items()):
        above = _sample(surface, x, y, line.crs) - _sample(ground, x, y, line.crs)
        if i == 0:
            ax.fill_between(distance, 0, above, color=paint[name], alpha=0.18, linewidth=0)
        ax.plot(distance, above, color=paint[name], linewidth=1.1 if i == 0 else 2, label=name)
    if len(heights.columns):
        shapes = footprints.geometry.to_crs(line.crs)
        crossed = shapes[shapes.intersects(path)]
        for column in heights.columns:
            label = _name(column)
            for key, shape in crossed.items():
                value = heights.at[key, column]
                if not np.isfinite(value):
                    continue
                for part in shapely.get_parts(shapely.intersection(shape, path)):
                    if part.length > 0:
                        ends = [path.project(shapely.Point(part.coords[i])) for i in (0, -1)]
                        ax.plot(ends, [value, value], color=paint[_name(column)], linewidth=3, solid_capstyle="butt", label=label)
                        label = None
    ax.set(xlabel="Distance along the line (m)", ylabel="Height above ground (m)", xlim=(0, path.length), ylim=(0, None))
    ax.legend(frameon=False, fontsize=9, loc="center left", bbox_to_anchor=(1.0, 0.5))
    return ax


def method_map(
    footprints: gpd.GeoDataFrame,
    heights: pd.DataFrame,
    reference: pd.Series | None = None,
    reference_label: str = "Reference",
    shape_height: pd.Series | None = None,
) -> fm.Map:
    """Map to switch between height estimates, and between their height and their error.

    Args:
        footprints (gpd.GeoDataFrame): Building footprints.
        heights (pd.DataFrame): Heights in metres, one column per estimate, on the index of ``footprints``.
        reference (pd.Series | None): Reference height in metres.
        reference_label (str): Name of the reference.
        shape_height (pd.Series | None): Height of the buildings in 3D. The default is the reference, then the first estimate.

    Returns:
        fancymaps.Map: The map. Errors are estimate minus reference, blue where too high and red where too low.
            The popup has one bar per estimate.
    """
    names = [_name(c) for c in heights.columns]
    table = gpd.GeoDataFrame({n: heights[c].round(1) for n, c in zip(names, heights.columns)}, geometry=footprints.geometry)
    values = list(names)
    if reference is not None:
        table[reference_label] = reference.round(1)
        values.insert(0, reference_label)
    solid = shape_height if shape_height is not None else table[values].bfill(axis=1).iloc[:, 0]
    table["_solid"] = solid.astype(float)
    table["Height (m)"] = [{k: float(v) for k, v in row.items() if np.isfinite(v)} or None for row in table[values].astype(float).to_dict("records")]
    top = max(float(np.nanpercentile(table[values].to_numpy(float), 98)), 1.0)
    views = []
    for name in values:
        scale = fm.ColorBy(name, ramp="viridis", domain=(0, top), label=f"Height, {name}", unit="m", missing=_UNKNOWN)
        views.append(fm.View(f"Height, {name}", color=scale, choices={"Source": name, "Show": "Height"}))
        if reference is None or name == reference_label:
            continue
        table[f"Error, {name}"] = (table[name] - table[reference_label]).round(1)
        scale = fm.ColorBy(f"Error, {name}", ramp="RdBu", domain=(-_ERROR_LIMIT, _ERROR_LIMIT), label=f"Error, {name}", unit="m", missing=_UNKNOWN)
        views.append(fm.View(f"Error, {name}", color=scale, choices={"Source": name, "Show": "Error"}))
    out = fm.Map(basemaps=["satellite"])
    out.add(fm.Buildings(table, height="_solid", color=views[0].color, name="Buildings", popup=["Height (m)"], opacity=0.9))
    out.add(*views)
    return out.controls(sections=["view", "background"], open=True)
