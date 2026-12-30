"""Maps and charts of ``building_height`` results.

Not imported by :mod:`building_height` itself. Install the ``visualization``
extra and import ``building_height.visualization`` when you want a map.

- :func:`height_comparison_map` (:mod:`.height_comparison`): two or three
  values per building and their differences.
- :func:`error_dots`, :func:`ground_dots`, :func:`same_buildings_dots`, :func:`height_scatter`,
  :func:`height_profile` and  :func:`method_map` (:mod:`.method_comparison`): many estimates against a reference.
"""

from .height_comparison import height_comparison_map
from .method_comparison import error_dots, ground_dots, height_profile, height_scatter, method_map, same_buildings_dots

__all__ = ["error_dots", "ground_dots", "height_comparison_map", "height_profile", "height_scatter", "method_map", "same_buildings_dots"]
