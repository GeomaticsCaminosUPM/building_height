"""Build a multi-layer, mutually-exclusive choropleth folium map.

:func:`layered_choropleth_map` is the generic engine behind every map in
this subpackage: given a GeoDataFrame and a list of :class:`LayerSpec`, it
adds one colored ``folium.FeatureGroup`` per spec plus its own legend
(:mod:`._legend`), and wires them into a single
``folium.plugins.GroupedLayerControl`` with ``exclusive_groups=True`` so
switching one layer on turns the others off (radio-button style) -- with
its legend following suit.

Legend visibility is bound via a JS handler deferred to
``window.addEventListener('load', ...)``: folium/branca concatenate every
element's script into one shared ``<script>`` tag in document order, and our
handler necessarily references the map/feature-group JS variables *before*
they are declared later in that same tag (by the Map/FeatureGroup elements'
own scripts). Referencing them eagerly throws a ``ReferenceError`` that
aborts the whole tag -- including the map initialization itself, leaving a
blank page. Deferring to the page's ``load`` event guarantees every variable
already exists by the time our handler runs, regardless of script order.
"""

from __future__ import annotations

from dataclasses import dataclass

import folium
import geopandas as gpd
from branca.colormap import LinearColormap
from folium.plugins import GroupedLayerControl

from ._legend import legend_html


@dataclass
class LayerSpec:
    """One toggleable choropleth layer.

    Attributes:
        column (str): Column in the GeoDataFrame this layer colors by.
        name (str): Label shown in the layer control.
        colormap (LinearColormap): Colormap mapping ``column`` values to fill colors.
        caption (str): Legend title for this layer.
        show (bool): Whether this layer starts visible (only one ``LayerSpec``
            passed to :func:`layered_choropleth_map` should set this ``True``).
    """

    column: str
    name: str
    colormap: LinearColormap
    caption: str
    show: bool = False


def _add_choropleth_layer(fmap: folium.Map, gdf: gpd.GeoDataFrame, spec: LayerSpec, tooltip_fields: list[str], tooltip_aliases: list[str]) -> folium.FeatureGroup:
    """Add one choropleth ``FeatureGroup`` for ``spec`` to ``fmap``.

    Args:
        fmap (folium.Map): Map to add the layer to.
        gdf (gpd.GeoDataFrame): Features to render, in EPSG:4326.
        spec (LayerSpec): Layer definition.
        tooltip_fields (list[str]): Columns shown in the hover tooltip.
        tooltip_aliases (list[str]): Labels for ``tooltip_fields``.

    Returns:
        folium.FeatureGroup: The added layer.
    """
    layer = folium.FeatureGroup(name=spec.name, show=spec.show)

    def style_function(feature, column=spec.column, colormap=spec.colormap):
        """Return the Leaflet style for one GeoJSON feature.

        Args:
            feature (dict): GeoJSON feature.
            column (str): Property colored by.
            colormap (LinearColormap): Value-to-color mapping.

        Returns:
            dict: Leaflet path style.
        """
        value = feature["properties"][column]
        return {
            "fillColor": colormap(value) if value is not None else "#808080",
            "color": "#333333",
            "weight": 0.5,
            "fillOpacity": 0.8,
        }

    # The layer's own colormap always reads `spec.column` (a raw numeric
    # value), which is not necessarily one of `tooltip_fields` (e.g. a
    # tooltip may show a pre-formatted display column instead) -- both need
    # to reach the GeoJSON properties, without duplicating a column that
    # happens to be both.
    columns = ["geometry", spec.column] + [f for f in tooltip_fields if f != spec.column]

    folium.GeoJson(
        gdf[columns],
        style_function=style_function,
        tooltip=folium.GeoJsonTooltip(fields=tooltip_fields, aliases=tooltip_aliases, localize=True),
    ).add_to(layer)
    layer.add_to(fmap)
    return layer


def _bind_legend_visibility(fmap: folium.Map, div_id: str, layer: folium.FeatureGroup) -> None:
    """Show/hide the legend ``div_id`` whenever ``layer`` is toggled.

    Args:
        fmap (folium.Map): Map holding the layer.
        div_id (str): DOM id of the legend container.
        layer (folium.FeatureGroup): Layer the legend follows.
    """
    fmap.get_root().script.add_child(
        folium.Element(
            f"""
            window.addEventListener('load', function() {{
                let legend = document.getElementById('{div_id}');
                {fmap.get_name()}.on('overlayadd', function(e) {{ if (e.layer === {layer.get_name()}) legend.style.display = 'block'; }});
                {fmap.get_name()}.on('overlayremove', function(e) {{ if (e.layer === {layer.get_name()}) legend.style.display = 'none'; }});
            }});
            """
        )
    )


def layered_choropleth_map(
    gdf: gpd.GeoDataFrame,
    layers: list[LayerSpec],
    tooltip_fields: list[str],
    tooltip_aliases: list[str],
    group_name: str = "Layer",
    zoom_start: int = 17,
    tiles: str = "cartodbpositron",
) -> folium.Map:
    """Render a GeoDataFrame as a folium map with mutually-exclusive, legended layers.

    Args:
        gdf (gpd.GeoDataFrame): Frame to render, in any CRS (reprojected to EPSG:4326).
        layers (list[LayerSpec]): One :class:`LayerSpec` per toggleable layer.
        tooltip_fields (list[str]): Columns shown in each feature's hover tooltip.
        tooltip_aliases (list[str]): Labels for ``tooltip_fields``, same order.
        group_name (str): Label for the exclusive layer-control group.
        zoom_start (int): Initial map zoom level.
        tiles (str): Folium/Leaflet basemap tile name.

    Returns:
        folium.Map: One layer per spec (exactly one visible at a
            time) and a matching legend that shows/hides with its layer.
    """
    wgs84 = gdf.to_crs(4326)
    center = wgs84.union_all().centroid
    fmap = folium.Map(location=[center.y, center.x], zoom_start=zoom_start, tiles=tiles)

    feature_groups = []
    for i, spec in enumerate(layers):
        layer = _add_choropleth_layer(fmap, wgs84, spec, tooltip_fields, tooltip_aliases)
        div_id = f"choropleth_legend_{i}"
        fmap.get_root().html.add_child(folium.Element(legend_html(div_id, spec.caption, spec.colormap, visible=spec.show)))
        _bind_legend_visibility(fmap, div_id, layer)
        feature_groups.append(layer)

    GroupedLayerControl(groups={group_name: feature_groups}, exclusive_groups=True, collapsed=False).add_to(fmap)

    fmap.fit_bounds(fmap.get_bounds())
    return fmap
