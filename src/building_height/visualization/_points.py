"""Render a set of DTM ground seed points as a folium marker layer.

Used to overlay the actual ground sample points a DTM method interpolated
from (e.g. :func:`building_height.dtm.streets.from_streets` /
:func:`building_height.dtm.statistics.from_statistics` with
``return_points=True``) on top of the height comparison map, so the two
methods' point coverage and density can be visually compared. Each layer
gets one fixed color and one marker shape (circle or square), independent of
the point's own value, so the two methods stay visually distinguishable
regardless of how their height legends are colored.
"""

from __future__ import annotations

import folium
import geopandas as gpd


def add_point_layer(
    fmap: folium.Map,
    points: gpd.GeoDataFrame,
    name: str,
    color: str,
    shape: str = "circle",
    value_column: str = "height",
    max_points: int = 3000,
    show: bool = True,
) -> folium.FeatureGroup:
    """Add a set of points to a folium map as a single-color, single-shape marker layer.

    Args:
        fmap (folium.Map): Map to add the layer to.
        points (gpd.GeoDataFrame): Point geometries with a ``value_column``.
        name (str): Layer name shown in the layer control.
        color (str): CSS color for every marker in this layer.
        shape (str): ``"circle"``, ``"square"`` or ``"triangle"``.
        value_column (str): Column shown in each marker's tooltip.
        max_points (int): Above this many rows, a random subsample is shown
            (display only) to keep the page responsive.
        show (bool): Whether the layer starts visible.

    Returns:
        folium.FeatureGroup: The layer the markers were added to.
    """
    if len(points) > max_points:
        points = points.sample(max_points, random_state=0)

    wgs84 = points.to_crs(4326)
    layer = folium.FeatureGroup(name=name, show=show)

    for geom, value in zip(wgs84.geometry, wgs84[value_column]):
        tooltip = f"{name}: {value:.2f} m"
        if shape == "square":
            icon = folium.DivIcon(html=f'<div style="width:7px;height:7px;background:{color};border:1px solid #222;"></div>')
            folium.Marker(location=[geom.y, geom.x], icon=icon, tooltip=tooltip).add_to(layer)
        elif shape == "triangle":
            icon = folium.DivIcon(html=(
                f'<div style="width:0;height:0;border-left:5px solid transparent;'
                f'border-right:5px solid transparent;border-bottom:9px solid {color};"></div>'
            ))
            folium.Marker(location=[geom.y, geom.x], icon=icon, tooltip=tooltip).add_to(layer)
        else:
            folium.CircleMarker(
                location=[geom.y, geom.x], radius=4, color="#222", weight=0.5,
                fill=True, fill_color=color, fill_opacity=0.9, tooltip=tooltip,
            ).add_to(layer)

    layer.add_to(fmap)
    return layer
