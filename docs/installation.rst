Installation
============

This project is set up to be used with `uv <https://docs.astral.sh/uv/>`_:

.. code-block:: bash

   uv sync                        # creates .venv and installs the package + dependencies
   uv sync --extra dev            # also installs pytest
   uv sync --extra visualization  # folium/branca/ipykernel/matplotlib (building_height.visualization + examples)
   uv sync --extra remote         # building_height.remote (public-data heights)
   uv sync --group docs           # Sphinx + furo, to build this site

Plain ``pip`` also works:

.. code-block:: bash

   pip install "building_height @ git+https://github.com/GeomaticsCaminosUPM/building_height"

``footprint_attributes`` and ``footprint-downloaders`` are installed straight
from GitHub as declared in ``pyproject.toml``. OSM street downloads
(``dtm.from_streets``, ``surroundings.from_streets``) need internet access
but go through the primary OSM API directly (``building_height._osm``), not
the Overpass API.

Building the docs
-----------------

.. code-block:: bash

   uv sync --group docs
   uv run sphinx-build -b html docs site   # static site output to site/

Notebooks are rendered with ``nbsphinx`` (``pandoc`` must be installed) and
are not executed during the build.
