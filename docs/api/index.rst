API reference
=============

Auto-generated from the package's own docstrings (Google style). See
:doc:`../concepts` for the narrative write-up of the algorithms.

.. list-table::
   :header-rows: 1
   :widths: 35 65

   * - Module
     - Purpose
   * - :doc:`building_height.dtm <dtm>`
     - DTM, four methods: ``from_streets``, ``from_statistics``, ``from_buildings``, ``from_global``.
   * - :doc:`building_height.height <height>`
     - Building height per footprint (``height_statistics``, ``building_height``).
   * - :doc:`building_height.pipeline <pipeline>`
     - Run the four DTM methods and heights in one call.
   * - :doc:`building_height.global_dem <global_dem>`
     - Download global DEMs (FABDEM, GEDTM30, Copernicus GLO-30).
   * - :doc:`building_height.preprocessing <preprocessing>`
     - Warp a drone DSM to a metric working copy.
   * - :doc:`building_height.validation <validation>`
     - Compare heights with a floor survey / reference height.
   * - :doc:`building_height.roof_parts <roof_parts>`
     - Roof segmentation into structural parts.
   * - :doc:`building_height.roof_gradient <roof_gradient>`
     - Per-part and whole-roof inclination/pitch classification.
   * - :doc:`building_height.surroundings <surroundings>`
     - Ground slope and bearing around a building.
   * - :doc:`building_height.slenderness <slenderness>`
     - Height / horizontal-size ratio.
   * - :doc:`building_height.consolidate <consolidate>`
     - Final ``height`` / ``n_floors`` from ranked source columns.
   * - :doc:`building_height.defaults <defaults>`
     - Every tunable parameter's default value, in one place.
   * - :doc:`building_height.visualization <visualization>`
     - Interactive folium maps (requires the ``visualization`` extra).
   * - :doc:`building_height.remote <remote>`
     - Heights from public data when there is no local DSM (requires the ``remote`` extra).

.. toctree::
   :hidden:

   dtm
   height
   pipeline
   global_dem
   preprocessing
   validation
   roof_parts
   roof_gradient
   surroundings
   slenderness
   consolidate
   defaults
   visualization
   remote
