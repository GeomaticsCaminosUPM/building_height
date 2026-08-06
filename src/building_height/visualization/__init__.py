"""Interactive (folium) map rendering for `building_height` results.

Not imported by :mod:`building_height` itself -- these helpers pull in
``folium``/``branca``, an optional dependency (install with the
``visualization`` extra: ``uv sync --extra visualization`` or
``pip install building_height[visualization]``) not needed for the core
DSM/DTM/height pipeline. Import ``building_height.visualization`` explicitly
when you want a map.

- :func:`layered_choropleth_map` (:mod:`._layers`) -- the generic engine: a
  GeoDataFrame plus a list of :class:`LayerSpec` becomes a folium map with
  one mutually-exclusive, legended choropleth layer per spec.
- :func:`height_comparison_map` (:mod:`.height_comparison`) -- a ready-made
  three-layer map (value A / value B / signed difference) for comparing the
  same per-building attribute computed by two different methods, e.g. the
  two `building_height.dtm` methods.
"""

from ._layers import LayerSpec, layered_choropleth_map
from .height_comparison import height_comparison_map

__all__ = ["layered_choropleth_map", "LayerSpec", "height_comparison_map"]
