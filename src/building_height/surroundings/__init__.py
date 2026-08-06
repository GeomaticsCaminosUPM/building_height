"""Terrain gradient (slope magnitude and compass bearing) around a building.

Complements :mod:`building_height.dtm`: rather than building a full terrain
raster, this subpackage estimates the local ground slope right around each
building footprint -- useful, for instance, to characterize how a building
sits on sloped terrain, or as a quick sanity check on a DTM patch. Both
functions fit a single plane (least squares, with one robust outlier-removal
pass, :func:`building_height._geometry.fit_plane_gradient`) through elevation
samples taken near the building and report ``(gradient, direction)`` where
``direction`` is a compass bearing (degrees clockwise from north, projected
to UTM) pointing in the direction of steepest **ascent**.

Two ways to gather the elevation samples:

- :func:`building_height.surroundings.from_streets` -- samples the DSM along
  the OSM street network within ``search_radius`` of each footprint (buffered
  by ``street_buffer``), i.e. "what is the slope of the street(s) this
  building fronts onto".
- :func:`building_height.surroundings.from_local_terrain` -- samples the DSM
  in a ring directly around each footprint (buffered outward by
  ``ring_buffer``, with the footprint itself and an inner ``exclude_buffer``
  removed), with no external vector data required, i.e. "what is the slope of
  the ground immediately surrounding this building".

Both exclude the building's own footprint (and, for the street variant,
other buildings) from the sampled area, since wall/roof pixels would bias the
fitted plane.
"""

from .local import from_local_terrain
from .streets import from_streets

__all__ = ["from_streets", "from_local_terrain"]
