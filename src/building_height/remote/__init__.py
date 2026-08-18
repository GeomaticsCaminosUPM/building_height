"""Per-building height estimates for a city with no local DSM.

This package does not re-implement DSM to height extraction. It reuses
building_height (a real dependency, see pyproject.toml) for that, and
adds two things building_height does not have on its own: a way to
source a DSM or a direct per-building height from public data when no
local high-resolution DSM exists, and a calibration layer that measures
each public source's real local error against building_height's output
on a real DSM in a reference city, then fuses sources with
inverse-variance weighting into a calibrated estimate with a stated
uncertainty interval.

See README.md for the full methodology and the sources evaluated.
"""

from __future__ import annotations
