"""Hand-rolled HTML/CSS legend for a single choropleth layer on a folium map.

``branca``'s built-in ``LinearColormap.add_to(map)`` legend template selects
its target ``<div>`` with a bare ``d3.select(".legend.leaflet-control")`` --
no per-instance id or class -- so several legends added to the same map all
collide into the *first* one's div instead of each getting their own. This
module sidesteps that by building a small, self-contained legend ``<div>``
with a real unique id, letting :mod:`._layers` show/hide it independently in
sync with its matching layer's visibility.
"""

from __future__ import annotations

import numpy as np
from branca.colormap import LinearColormap


def legend_html(div_id: str, caption: str, colormap: LinearColormap, visible: bool, n_stops: int = 6) -> str:
    """Render a positioned, id-tagged gradient-bar legend as a raw HTML string.

    Args:
        div_id (str): Unique DOM id for the legend's container div.
        caption (str): Legend title shown above the gradient bar.
        colormap (LinearColormap): Colormap the gradient bar and min/max labels are drawn from.
        visible (bool): Initial CSS visibility (``display: block`` vs ``none``).
        n_stops (int): Number of color samples used to build the CSS gradient.

    Returns:
        str: A standalone ``<div>...</div>`` HTML snippet, fixed-positioned bottom-left.
    """
    stops = np.linspace(colormap.vmin, colormap.vmax, n_stops)
    gradient = ", ".join(colormap(v) for v in stops)
    display = "block" if visible else "none"
    return f"""
    <div id="{div_id}" style="
        display:{display}; position: fixed; bottom: 30px; left: 30px; z-index: 9999;
        background: white; padding: 8px 10px; border: 1px solid #999; border-radius: 4px;
        font-size: 12px; font-family: sans-serif; box-shadow: 0 1px 4px rgba(0,0,0,0.3);">
      <div style="margin-bottom: 4px;">{caption}</div>
      <div style="width: 180px; height: 12px; background: linear-gradient(to right, {gradient});"></div>
      <div style="display:flex; justify-content: space-between;">
        <span>{colormap.vmin:.1f}</span><span>{colormap.vmax:.1f}</span>
      </div>
    </div>
    """
