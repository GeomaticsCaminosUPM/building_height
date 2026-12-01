building_height.remote
======================

Per-building heights without a local DSM: public sources (GBA, GHS-BUILT-H,
Copernicus GLO-30), calibrated against a real DSM in a reference city and
fused with inverse-variance weights. Requires the ``remote`` extra. CLI:
``building-height-remote`` (example config in
`examples/remote_heights <https://github.com/GeomaticsCaminosUPM/building_height/tree/main/examples/remote_heights>`_).

Overview
--------

.. automodule:: building_height.remote
   :members:
   :show-inheritance:

Configuration
-------------

.. automodule:: building_height.remote.config
   :members:
   :show-inheritance:

Pipeline
--------

.. automodule:: building_height.remote.pipeline
   :members:
   :show-inheritance:

.. automodule:: building_height.remote.cli
   :members:
   :show-inheritance:

.. automodule:: building_height.remote.footprints
   :members:
   :show-inheritance:

Sources
-------

.. automodule:: building_height.remote.sources.gba
   :members:
   :show-inheritance:

.. automodule:: building_height.remote.sources.ghsl_built_h
   :members:
   :show-inheritance:

.. automodule:: building_height.remote.sources.copernicus_dsm
   :members:
   :show-inheritance:

Calibration
-----------

.. automodule:: building_height.remote.calibration.reference
   :members:
   :show-inheritance:

.. automodule:: building_height.remote.calibration.error_model
   :members:
   :show-inheritance:

.. automodule:: building_height.remote.calibration.fusion
   :members:
   :show-inheritance:

Outputs and quality
-------------------

.. automodule:: building_height.remote.outputs
   :members:
   :show-inheritance:

.. automodule:: building_height.remote.quality
   :members:
   :show-inheritance:

