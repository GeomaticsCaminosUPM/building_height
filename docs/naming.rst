Naming and priorities
=====================

The columns this package reads and writes. The full project convention (camelCase words, ``rs_`` for remote
sensing, source prefixes) is described in the exposure_database documentation. Here only what the height
consolidation needs.

Columns it reads
----------------

A source column is ``<source>_<quantity>``. **the prefix only names the source, the suffix decides the unit**.

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - Column
     - Meaning
   * - ``<source>_height``
     - height in metres (below 2 m is invalid)
   * - ``<source>_nFloors``
     - count of floors (below 1 is invalid)

``<source>`` is ``survey`` (field survey), ``cadaster``, ``photo`` (photogrammetry, drone, lidar), ``vantor``,
``overture``, ``osm``, ``gba`` or ``microsoft``. Old names are renamed with a warning (``drone_height`` to
``photo_height``, ``cadastre_*`` / ``catastro_*`` to ``cadaster_*``, any ``<prefix>_n_floors`` to
``<prefix>_nFloors``, ``overture_num_floors`` and ``osm_levels`` to ``overture_nFloors`` and ``osm_nFloors``).
Ambiguous names such as ``height`` are never guessed: map them, for example ``column_map={"height": "survey_height"}``.

Columns it writes
-----------------

.. list-table::
   :header-rows: 1
   :widths: 28 72

   * - Column
     - Meaning
   * - ``height``
     - final height in metres (first valid column of ``height_priority``)
   * - ``heightSource``
     - name of the source of ``height``: ``photo``, ``cadaster``, ``vantor``, ``user_survey`` (``survey_*`` and any
       own prefix, unless ``source_names`` says otherwise), ``overture``, ``osm``, ``gba``, ``microsoft``
   * - ``heightColumn``
     - the column ``height`` came from (for example ``overture_nFloors``)
   * - ``nFloors``
     - final count of floors (nullable integer)
   * - ``nFloorsSource``
     - source name of the winning count, or ``height`` when derived from the height
   * - ``nFloorsColumn``
     - the count column it came from, or ``height`` when derived
   * - ``gba_height``, ``microsoft_height``
     - added by ``complete_heights`` for buildings without a better height
   * - ``attrs["floor_height"]``
     - floor height used (m). ``attrs["floor_height_source"]`` is ``user``, ``median`` or ``default``.
       ``attrs["floor_height_n"]`` the buildings behind a median

Heights measured by this package (``building_height()``, ``remote``) keep their own names (``roof_elevation``,
``ground_elevation``, ``building_height``, ``height_estimate``, ``height_stderr``, metres). To rank them with
other sources copy them to a source column, for example ``gdf["photo_height"] = gdf["building_height"]``.

Priority lists
--------------

**The order comes only from two explicit lists**, best first, both replaceable (``height_priority=``,
``n_floors_priority=``):

.. list-table::
   :header-rows: 1
   :widths: 8 46 46

   * - Rank
     - ``height_priority`` (default)
     - ``n_floors_priority`` (default)
   * - 1
     - ``photo_height``
     - ``cadaster_nFloors``
   * - 2
     - ``cadaster_height``
     - ``survey_nFloors``
   * - 3
     - ``vantor_height``
     - ``overture_nFloors``
   * - 4
     - ``cadaster_nFloors`` (count)
     - ``osm_nFloors``
   * - 5
     - ``survey_height``
     -
   * - 6
     - ``survey_nFloors`` (count)
     -
   * - 7-10
     - ``overture_height``, ``overture_nFloors``, ``osm_height``, ``osm_nFloors``
     -
   * - 11-12
     - ``gba_height``, ``microsoft_height``
     -

- A column in ``n_floors_priority`` **is a count of floors**. A column only in ``height_priority`` **is a height in
  metres**. A count that ranks in ``height_priority`` is multiplied by the floor height.
- ``height`` is the first valid column of ``height_priority``. ``nFloors`` is the first valid count of
  ``n_floors_priority``, else ``round(height / floor height)`` (``nFloorsSource = nFloorsColumn = "height"``).

**How does the code rank a column with my own prefix (``lidar_height``)?** It does not guess from the prefix.
A ``*_height`` or ``*_nFloors`` column that is in the data but in neither list is added **after** the listed
columns, one warning names it, and its source name is ``user_survey`` (or what ``source_names`` says). Add it to
the list to choose its rank, for example
``height_priority=["lidar_height", *building_height.PRIORITY]``.

Floor height
------------

2.9 m, or the median ``height / nFloors`` when at least 50 buildings have **both** a trusted floor count
(``good_n_floors``: cadaster, survey, Overture, OSM) **and** a trusted height (``good_heights``: photo, cadaster,
vantor, survey, Overture, OSM, never the modelled GBA / Microsoft heights). The two values may come from different
sources of the same building (a count from OSM and a height from Overture). The number of buildings used is
``attrs["floor_height_n"]``.
