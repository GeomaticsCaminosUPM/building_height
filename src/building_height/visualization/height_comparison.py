"""Map comparing a per-building value computed two or three ways.

Typically ``building_height`` from the DTMs of :func:`building_height.dtm.from_streets`,
:func:`~building_height.dtm.from_statistics` and :func:`~building_height.dtm.from_buildings`.
The "View" menu switches between the values and their pairwise differences. Ground seed
points of each DTM, when given, are extra layers that can be switched off.
"""

from __future__ import annotations

from itertools import combinations

import fancymaps as fm
import geopandas as gpd
import numpy as np

_POINT_COLORS = ("#0072B2", "#D55E00", "#009E73")  # colour-blind safe
_MAX_POINTS = 3000


def height_comparison_map(
    comparison: gpd.GeoDataFrame,
    column_a: str = "height_from_streets",
    column_b: str = "height_from_statistics",
    label_a: str = "Method A",
    label_b: str = "Method B",
    points_a: gpd.GeoDataFrame | None = None,
    points_b: gpd.GeoDataFrame | None = None,
    column_c: str | None = None,
    label_c: str = "Method C",
    points_c: gpd.GeoDataFrame | None = None,
) -> fm.Map:
    """Map of two or three values per building and their differences.

    Args:
        comparison (gpd.GeoDataFrame): Footprints with the value columns, in metres.
        column_a (str): First value column.
        column_b (str): Second value column.
        label_a (str): Name of the first method.
        label_b (str): Name of the second method.
        points_a (gpd.GeoDataFrame | None): Ground points of the first method, with ``height``.
        points_b (gpd.GeoDataFrame | None): Ground points of the second method.
        column_c (str | None): Optional third value column.
        label_c (str): Name of the third method.
        points_c (gpd.GeoDataFrame | None): Ground points of the third method.

    Returns:
        fancymaps.Map: One view per value and per difference.
    """
    methods = [(column_a, label_a, points_a), (column_b, label_b, points_b)]
    if column_c:
        methods.append((column_c, label_c, points_c))
    table = comparison.copy()
    top = max(float(np.nanmax(table[[c for c, _, _ in methods]].to_numpy(float))), 1.0)
    scales = [fm.ColorBy(c, ramp="YlOrRd", domain=(0, top), label=label, unit="m") for c, label, _ in methods]
    for (a, label_i, _), (b, label_j, _) in combinations(methods, 2):
        column = f"diff_{a}_{b}"
        table[column] = table[a] - table[b]
        bound = max(float(table[column].abs().max()), 0.5)
        scales.append(fm.ColorBy(column, ramp="RdBu", domain=(-bound, bound),
                                 label=f"Difference ({label_i} - {label_j})", unit="m"))

    out = fm.Map()
    out.add(fm.Polygons(table, color=scales[0], name="Buildings", popup=[s.column for s in scales]))
    for (_, label, points), color in zip(methods, _POINT_COLORS):
        if points is not None:
            shown = points.sample(min(len(points), _MAX_POINTS), random_state=0)
            out.add(fm.Points(shown, color=color, name=f"Ground points {label}", popup=["height"]))
    out.add(*[fm.View(s.label, color=s) for s in scales])
    return out
