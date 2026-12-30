"""Digital Terrain Model (DTM, i.e. bare-earth elevation) extraction from a DSM.

A Digital Surface Model (DSM) records the elevation of the first reflective
surface a sensor sees -- roofs, tree canopies, cars, power lines -- while a
Digital Terrain Model (DTM) records only the elevation of the bare ground.
Building height is, by definition, ``DSM - DTM`` sampled over a footprint, so
producing a trustworthy DTM under every building is the foundation the rest
of this package builds on.

Methods that look for the ground in one way each:

==============================  =====================================================
:func:`from_streets`            DSM along OpenStreetMap streets
:func:`from_statistics`         low percentile in a moving window
:func:`from_buildings`          ring around each footprint
:func:`from_global`             global terrain model, aligned to the DSM
:func:`from_pmf`                progressive morphological filter
:func:`from_smrf`               simple morphological filter
:func:`from_cloth`              cloth laid on the upside-down DSM
:func:`from_progressive_tin`    triangles densified from the lowest points
:func:`from_watershed`          low part of each watershed segment
:func:`from_bulldozer`          Bulldozer of CNES, optional dependency
==============================  =====================================================

All take a DSM path and return an array on the same working grid. The last
six are ground filters. They share :mod:`building_height.dtm._ground` and
work with or without footprints.
"""
from .buildings import from_buildings
from .bulldozer import from_bulldozer
from .cloth import from_cloth
from .global_dtm import estimate_vertical_offset, from_global
from .morphology import from_pmf, from_smrf
from .progressive_tin import from_progressive_tin
from .statistics import from_statistics
from .streets import from_streets
from .watershed import from_watershed

__all__ = [
    "from_streets", "from_statistics", "from_buildings", "from_global", "from_pmf", "from_smrf", "from_cloth",
    "from_progressive_tin", "from_watershed", "from_bulldozer", "estimate_vertical_offset",
]
