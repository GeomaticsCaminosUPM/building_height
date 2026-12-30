"""building_height -- DSM-based building height, roof segmentation and roof-pitch analysis.

This package turns a raw Digital Surface Model (DSM) plus building footprint
polygons into a set of per-building attributes commonly needed in urban and
seismic-risk analysis:

- :mod:`building_height.dtm` -- Digital Terrain Model (bare-earth) extraction,
  four independent methods: (1) sampling the DSM along OpenStreetMap streets
  away from footprints (:func:`building_height.dtm.from_streets`), (2) a
  moving-window low percentile of the DSM around every pixel
  (:func:`building_height.dtm.from_statistics`), (3) a ring around each
  footprint (:func:`building_height.dtm.from_buildings`) and (4) a free
  global bare-earth DTM vertically aligned to the DSM
  (:func:`building_height.dtm.from_global`).
- :mod:`building_height.preprocessing` -- warp a raw drone DSM to a
  projected, metric working copy (:func:`building_height.preprocessing.prepare_dsm`).
- :mod:`building_height.height` -- robust building height (roof elevation
  minus ground elevation) per footprint, resistant to antennas, multi-part
  roofs and footprint-edge mixed pixels (:func:`building_height.height.building_height`).
- :mod:`building_height.roof_parts` -- segmentation of each roof into
  structurally distinct parts using gradient-continuity analysis, with
  right-angle-preferring polygon regularization
  (:func:`building_height.roof_parts.roof_parts`).
- :mod:`building_height.roof_gradient` -- per-part and whole-roof inclination
  analysis, including a simple whole-footprint median gradient
  (:func:`building_height.roof_gradient.median_gradient`) and roof pitch
  pattern classification into flat / single-pitch / gable / hip / complex
  (:func:`building_height.roof_gradient.classify_roof_direction`).
- :mod:`building_height.surroundings` -- ground slope magnitude and compass
  bearing around a building, either from the OSM street network
  (:func:`building_height.surroundings.from_streets`) or from local DSM
  statistics with no street data
  (:func:`building_height.surroundings.from_local_terrain`).
- :mod:`building_height.slenderness` -- height-to-footprint-size slenderness,
  using `footprint_attributes <https://github.com/GeomaticsCaminosUPM/footprint_attributes>`_
  for the horizontal size (:func:`building_height.slenderness.slenderness`).
- :mod:`building_height.consolidate` -- final ``height`` and ``nFloors`` from your heights (survey, drone, Vantor) and
  the public ones (:func:`building_height.consolidate.assign_heights`).
- :mod:`building_height.comparison` -- surfaces, ground methods and public heights compared on the same buildings.
- :mod:`building_height.remote` -- heights from public data with a calibrated error, where there is no local DSM.
- :mod:`building_height.defaults` -- every tunable parameter's default value,
  in one place.

Direction convention: everywhere this package reports a "direction" (roof
part downslope aspect, street/terrain gradient direction), it is a **compass
bearing** -- degrees clockwise from north -- computed after reprojecting to a
metric (UTM) coordinate reference system, never a raw mathematical angle.

Public heights are downloaded and matched to footprints by :mod:`pygeofeatures.buildings`.

See each module's docstring for the underlying methodology and formulas.
"""

from . import consolidate, defaults, dtm, height, preprocessing, roof_gradient, roof_parts, slenderness, surroundings
from .consolidate import PRIORITY, assign_heights, consolidate_heights

__all__ = ["PRIORITY", "assign_heights", "consolidate", "consolidate_heights", "dtm", "height", "preprocessing", "roof_gradient", "roof_parts", "slenderness", "surroundings", "defaults"]
