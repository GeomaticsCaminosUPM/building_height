"""Digital Terrain Model (DTM, i.e. bare-earth elevation) extraction from a DSM.

A Digital Surface Model (DSM) records the elevation of the first reflective
surface a sensor sees -- roofs, tree canopies, cars, power lines -- while a
Digital Terrain Model (DTM) records only the elevation of the bare ground.
Building height is, by definition, ``DSM - DTM`` sampled over a footprint, so
producing a trustworthy DTM under every building is the foundation the rest
of this package builds on.

This subpackage implements two independent strategies to go from DSM to DTM,
sharing the same three-stage pipeline (find scattered ground seed points,
reject unreliable seeds by their local gradient, interpolate the survivors
into a continuous raster) implemented once in :mod:`building_height.dtm._refine`:

- :func:`from_streets` (:mod:`building_height.dtm.streets`) -- Method A: seeds
  come from sampling the DSM along OpenStreetMap street centerlines, which are
  almost always at ground level.
- :func:`from_statistics` (:mod:`building_height.dtm.statistics`) -- Method B:
  the DSM is split into a grid of square chunks and a robust low percentile
  of each chunk's pixels is taken as its ground seed, with no external vector
  data required (building footprints, if given, are additionally excluded
  from each chunk first). Unlike a purely morphological filter, this has no
  minimum-object-width assumption, so it stays robust over dense vegetation
  and buildings without a mapped footprint.
- :func:`from_buildings` (:mod:`building_height.dtm.buildings`) -- Method C:
  footprints are **mandatory**. Each building's own ground elevation is
  estimated from the ring around its footprint (outer minus inner buffer) and
  written into every pixel of that specific footprint; the gaps between
  buildings are filled the same way as the other methods (TIN interpolation).

Methods A and B accept building footprints and a configurable exclusion
``buffer`` (default 10 m) so that no ground sample is ever drawn from inside a
building or its immediate surroundings (:mod:`building_height._geometry`);
method C instead requires footprints outright, since it uses them as its unit
of ground estimation rather than merely excluding them.
"""

from .buildings import from_buildings
from .global_dtm import estimate_vertical_offset, from_global
from .statistics import from_statistics
from .streets import from_streets

__all__ = ["from_streets", "from_statistics", "from_buildings", "from_global", "estimate_vertical_offset"]
