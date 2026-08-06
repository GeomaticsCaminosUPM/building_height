"""Interactive map comparing a building attribute computed two or three different ways.

:func:`height_comparison_map` is built for comparing the same per-building
value (typically ``building_height``) computed via two or three different
pipelines -- e.g. against `dtm.from_streets`, `dtm.from_statistics` and
`dtm.from_buildings` DTMs -- but works for any numeric columns. It shows
mutually-exclusive layers on a
:func:`building_height.visualization.layered_choropleth_map`: one per value
column given, plus every pairwise signed difference between them (A - B, and
also A - C / B - C when a third method is given) on a diverging,
zero-centered colormap.

A height cannot physically be negative (see
:mod:`building_height.height`'s "Negative heights" section) -- rather than
hide values below zero, which would make it harder to see *how much* data a
DTM's interpolation gaps or roof-read failures affect, this map shows every
value it is given, but renders a negative one in red in its tooltip so it
reads as suspect at a glance without being suppressed.

If the DTM ground seed points behind each method are also passed (e.g. from
``dtm.from_streets(..., return_points=True)``), they are overlaid as extra
marker layers -- one fixed color and shape per method (circles for A,
squares for B, triangles for C), independent of the height layers'
colormaps -- toggleable via their own layer control, so each method's point
coverage and density can be inspected directly alongside the height comparison.
"""

from __future__ import annotations

import folium
import geopandas as gpd
import numpy as np
from branca.colormap import linear

from ._layers import LayerSpec, layered_choropleth_map
from ._points import add_point_layer

_POINTS_COLORS = {"a": "#1f78b4", "b": "#e6550d", "c": "#33a02c"}  # blue, orange, green
_POINTS_SHAPES = {"a": "circle", "b": "square", "c": "triangle"}
_NEGATIVE_STYLE = 'color:#c0392b;font-weight:600'


def _display_column(gdf: gpd.GeoDataFrame, column: str) -> str:
    """Add (or reuse) a `{column}__display` column: the value formatted as HTML, red if negative."""
    display_column = f"{column}__display"
    if display_column not in gdf.columns:
        gdf[display_column] = gdf[column].apply(
            lambda v: "-" if v is None or np.isnan(v) else (f'<span style="{_NEGATIVE_STYLE}">{v:.2f} m</span>' if v < 0 else f"{v:.2f} m")
        )
    return display_column


def height_comparison_map(
    comparison: gpd.GeoDataFrame,
    column_a: str = "height_from_streets",
    column_b: str = "height_from_statistics",
    label_a: str = "Method A",
    label_b: str = "Method B",
    short_label_a: str | None = None,
    short_label_b: str | None = None,
    points_a: gpd.GeoDataFrame | None = None,
    points_b: gpd.GeoDataFrame | None = None,
    column_c: str | None = None,
    label_c: str = "Method C",
    short_label_c: str | None = None,
    points_c: gpd.GeoDataFrame | None = None,
) -> folium.Map:
    """Build an interactive map comparing a value computed by two or three methods, per building.

    Args:
        comparison: GeoDataFrame with a ``geometry`` column, ``column_a``,
            ``column_b`` and, if given, ``column_c``.
        column_a: Name of the first value's column.
        column_b: Name of the second value's column.
        label_a: Human-readable label for ``column_a``'s own layer/tooltip/legend.
        label_b: Human-readable label for ``column_b``'s own layer/tooltip/legend.
        short_label_a: Shorter form of ``label_a`` used where it's combined
            with other text (a difference layer, the point-overlay layer)
            and a long label would get repetitive/unwieldy. Defaults to ``label_a``.
        short_label_b: Shorter form of ``label_b``; defaults to ``label_b``.
        points_a: Optional DTM ground seed points behind ``column_a`` (e.g.
            ``dtm.from_streets(..., return_points=True)``'s second return
            value), shown as blue circle markers.
        points_b: Optional DTM ground seed points behind ``column_b``, shown
            as orange square markers.
        column_c: Optional name of a third value's column (e.g. from
            ``dtm.from_buildings``). If given, adds a third value layer and
            its differences against A and B.
        label_c: Human-readable label for ``column_c``'s own layer/tooltip/legend.
        short_label_c: Shorter form of ``label_c``; defaults to ``label_c``.
        points_c: Optional DTM ground seed points behind ``column_c``, shown
            as green triangle markers.

    Returns:
        A ``folium.Map`` with one mutually-exclusive layer per value column
        given plus one per pairwise difference, each with its own legend,
        switchable via the layer control in the corner; plus, for every
        points argument given, an independently-toggleable marker layer of
        that method's DTM ground seed points. Negative values (physically
        impossible for a height) are shown in red in their tooltip.
    """
    short_label_a = short_label_a or label_a
    short_label_b = short_label_b or label_b
    short_label_c = short_label_c or label_c

    comparison = comparison.copy()

    value_specs = [(column_a, label_a, short_label_a), (column_b, label_b, short_label_b)]
    if column_c:
        value_specs.append((column_c, label_c, short_label_c))

    value_max = float(np.nanmax([comparison[c].max() for c, _, _ in value_specs]))
    value_colormap = linear.YlOrRd_09.scale(0, value_max)

    diff_pairs = [(0, 1)] if not column_c else [(0, 1), (0, 2), (1, 2)]
    for i, j in diff_pairs:
        col_i, col_j = value_specs[i][0], value_specs[j][0]
        diff_column = f"__diff_{col_i}_{col_j}"
        comparison[diff_column] = comparison[col_i] - comparison[col_j]

    layers = [
        LayerSpec(col, label, value_colormap, f"{label} (m)", show=(i == 0))
        for i, (col, label, _) in enumerate(value_specs)
    ]

    tooltip_fields = [_display_column(comparison, col) for col, _, _ in value_specs]
    tooltip_aliases = [label for _, label, _ in value_specs]

    for i, j in diff_pairs:
        col_i, col_j = value_specs[i][0], value_specs[j][0]
        short_i, short_j = value_specs[i][2], value_specs[j][2]
        diff_column = f"__diff_{col_i}_{col_j}"

        diff_abs_bound = max(float(comparison[diff_column].abs().max()), 0.5)
        diff_colormap = linear.RdBu_11.scale(-diff_abs_bound, diff_abs_bound)

        layers.append(LayerSpec(
            diff_column, f"Difference ({short_i} - {short_j})", diff_colormap,
            f"Difference: {short_i} - {short_j} (m)", show=False,
        ))
        tooltip_fields.append(diff_column)
        tooltip_aliases.append(f"Diff. {short_i} - {short_j}")

    fmap = layered_choropleth_map(
        comparison,
        layers=layers,
        tooltip_fields=tooltip_fields,
        tooltip_aliases=tooltip_aliases,
        group_name="Comparison",
    )

    points_by_method = {"a": (points_a, short_label_a), "b": (points_b, short_label_b), "c": (points_c, short_label_c)}
    if any(points is not None for points, _ in points_by_method.values()):
        for key, (points, short_label) in points_by_method.items():
            if points is not None:
                add_point_layer(fmap, points, f"Ground points - {short_label}", _POINTS_COLORS[key], shape=_POINTS_SHAPES[key], show=False)
        # Separate, independent (checkbox, not exclusive) control for the
        # point overlays -- they can be shown alongside whichever height
        # layer is currently selected in the GroupedLayerControl above.
        folium.LayerControl(collapsed=False).add_to(fmap)

    return fmap
