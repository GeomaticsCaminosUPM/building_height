Naming conventions
==================

How the height columns are named and ranked. The same convention is used by every package of the project.

The pattern
-----------

Source columns are named ``<source>_<quantity>``.

.. list-table::
   :header-rows: 1
   :widths: 24 76

   * - Prefix (source)
     - Where the value comes from
   * - ``survey_``
     - your own **field survey**
   * - ``cadaster_``
     - the **cadaster** / land registry
   * - ``photo_``
     - photogrammetry: drone or aerial photos, DSM, point cloud, lidar (old name ``drone_``)
   * - ``vantor_``
     - Vantor; you provide the footprints or heights
   * - ``overture_``, ``osm_``, ``gba_``, ``microsoft_``
     - open datasets that are downloaded (Overture Maps, OpenStreetMap, Global Building Atlas, Microsoft)

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - Suffix (quantity)
     - Meaning
   * - ``_height``
     - height in metres (values below 2 m are invalid)
   * - ``_n_floors``
     - count of floors (values below 1 are invalid)
   * - ``_year``
     - year of construction or last change
   * - ``_first_construction_year``, ``_last_modification_year``
     - first construction and last modification (cadaster)

Examples: ``survey_height``, ``survey_n_floors``, ``cadaster_n_floors``, ``cadaster_year``, ``photo_height``,
``vantor_height``. A prefix of your own works too (``lidar_height``): put it in a priority list and the package
uses it.

**Old and ambiguous names.** Old names are renamed with a warning: ``drone_height`` to ``photo_height``,
``catastro_*`` and ``cadastre_*`` to ``cadaster_*``, ``overture_num_floors`` to ``overture_n_floors``, ``osm_levels``
to ``osm_n_floors``. Ambiguous names such as ``height`` or ``num_floors`` are never guessed: map them, for example
``column_map={"height": "survey_height"}``.

Columns of the result
---------------------

.. list-table::
   :header-rows: 1
   :widths: 28 72

   * - Column
     - Meaning
   * - ``height``
     - final height in metres (first valid column of ``height_priority``)
   * - ``height_source``
     - NAME OF THE SOURCE of ``height``: ``photo``, ``cadaster``, ``vantor``, ``user_survey`` (``survey_*`` and any
       column with an unknown prefix, unless ``source_names`` says otherwise), ``overture``, ``osm``, ``gba``,
       ``microsoft``
   * - ``height_column``
     - the column ``height`` came from (for example ``overture_n_floors``)
   * - ``n_floors``
     - final count of floors (nullable integer)
   * - ``n_floors_source``
     - source name of the winning floor count, or ``height`` when derived from the height
   * - ``n_floors_column``
     - the count column it came from, or ``height`` when derived from the height
   * - ``gba_height``, ``microsoft_height``
     - added by ``complete_heights`` for buildings without a better height
   * - ``attrs["floor_height"]``
     - floor height used (m); ``attrs["floor_height_source"]`` is ``user``, ``median`` or ``default``
       and ``attrs["floor_height_n"]`` the buildings behind a median

Heights you measure with this package (``building_height()``, ``remote``) have their own names
(``roof_elevation``, ``ground_elevation``, ``building_height``, ``height_estimate``, ``height_stderr``, all in
metres). To rank them with other sources, copy them to a source column, for example
``gdf["photo_height"] = gdf["building_height"]``.

Priority lists
--------------

Two lists decide the result, **best source first**, and both can be replaced (``height_priority=``,
``n_floors_priority=``):

.. code-block:: text

   height_priority   = photo_height, cadaster_height, vantor_height, cadaster_n_floors, survey_height,
                       survey_n_floors, overture_height, overture_n_floors, osm_height, osm_n_floors,
                       gba_height, microsoft_height
   n_floors_priority = cadaster_n_floors, survey_n_floors, overture_n_floors, osm_n_floors

- A column in ``n_floors_priority`` **is a count of floors**; a column only in ``height_priority`` **is a height in
  metres**.
- ``height`` is the first valid column of ``height_priority``; a floor count that ranks there is multiplied by the
  floor height. ``height_source`` is the source name of the column used and ``height_column`` the column itself.
  A column with an unknown prefix (``lidar_height``) is ``user_survey``; pass ``source_names={"lidar": "vantor"}``
  to name it.
- ``n_floors`` is the first valid count of ``n_floors_priority``, else ``round(height / floor height)``
  (``n_floors_source = n_floors_column = "height"``).
- The floor height is 2.9 m, or the median ``height / n_floors`` of at least 50 buildings with a reliable count and
  a reliable height (``good_n_floors``, ``good_heights``; never GBA, Microsoft, Overture or OSM).

Ids
---

A footprint layer you provide can have an ``id`` column (or name it with ``id_column="refcat"``; an existing
``id`` is then kept as ``id_original``). Your ids are kept as strings; blanks become ``user/<row>`` and repeated
ids get a ``_2``, ``_3`` suffix. Downloaded footprints get ``<source>/<number>``. Ids stay unique after merging.

