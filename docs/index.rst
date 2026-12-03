building_height
===============

**DSM-based building height, roof segmentation and roof-pitch analysis.**

``building_height`` derives, from a Digital Surface Model (DSM) and building
footprint polygons:

- a **Digital Terrain Model (DTM)** via four independent methods (OSM
  streets, moving-window percentile, footprint rings, global DTM)
- robust **building height** per footprint (roof minus ground elevation)
- **roof segmentation** into structurally distinct parts
- **roof-pitch classification** (flat / single pitch / gable / hip / complex)
- **ground slope and bearing** around each building
- **building slenderness** (height / footprint aspect ratio)

Author: Miguel Ureña Pliego. Source code:
`github.com/GeomaticsCaminosUPM/building_height
<https://github.com/GeomaticsCaminosUPM/building_height>`_.

Pipeline
--------

.. code-block:: text

   DSM ──┬──> dtm.from_streets / from_statistics / from_buildings / from_global ──> DTM
         │                                                 │
         └────────────────────┬────────────────────────────┘
                               v
                     height.height_statistics / building_height ──> height, roof_elevation, ground_elevation
                     (pipeline.drone_heights runs every DTM method + heights in one call)
                               │
         DSM ──> roof_parts.roof_parts ──> per-part polygons, height, gradient, direction (bearing)
                               │
                     roof_gradient.median_gradient          (simple whole-footprint gradient)
                     roof_gradient.classify_roof_direction   (flat / single_pitch / gable / hip / complex)
                               │
         DSM ──> surroundings.from_streets / from_local_terrain ──> ground gradient + bearing around a building
                               │
         footprints + building_height ──> slenderness.slenderness   (uses footprint_attributes)

Every module has a detailed docstring explaining its methodology, and
direction values are always compass bearings (degrees clockwise from north),
computed in a projected (UTM) CRS.

Modules
-------

See :doc:`api/index` for the full list of modules with their reference pages.

.. toctree::
   :maxdepth: 2
   :caption: Contents

   installation
   concepts
   naming
   api/index
   examples
   citation
   license

Indices
-------

* :ref:`genindex`
* :ref:`modindex`
