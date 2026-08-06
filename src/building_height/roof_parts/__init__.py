"""Partition building roofs into structurally distinct parts.

A single footprint polygon frequently covers a roof made of several distinct
*parts*: a main volume and a lower annex, a stepped massing, independent
pitched sections around a hip roof, etc. This subpackage segments the DSM
surface inside each footprint into such parts and returns one polygon per
part, with each part's elevation, gradient magnitude and gradient bearing.

The key methodological requirement (and the reason this is not simply
"cluster pixels by elevation") is that **a uniformly sloped roof plane must
stay a single part even though its elevation varies smoothly and possibly by
several metres from eave to ridge**, while **a genuine structural step -- even
a small one -- must be split**. Clustering directly on elevation cannot tell
these apart: both look like "a range of heights". What *does* distinguish them
is the local elevation **gradient**: a smoothly sloped plane has a
continuous, roughly constant gradient field, whereas a structural
step/ridge/parapet produces a sharp, spatially localized spike in the
gradient magnitude, in exactly the pixels that sit on the discontinuity.

Pipeline (see the corresponding submodule for detail on each stage):

1. :mod:`._gradient_field` -- per-pixel gradient magnitude and compass
   bearing, with nodata gaps filled from their nearest valid pixel first.
2. :mod:`._segment` -- classifies pixels as gradient-continuous vs.
   discontinuous (a statistical, MAD-based outlier test on the roof's own
   gradient distribution), labels connected continuous regions as candidate
   parts, grows them to cover every pixel, and merges parts below a minimum
   size into their nearest larger neighbour.
3. :mod:`._vectorize` -- vectorizes each surviving label
   (``rasterio.features.shapes``), regularizes the polygon to prefer
   straight, right-angled edges (:mod:`building_height._regularize`), and
   summarizes the part's median elevation, mean gradient magnitude and
   magnitude-weighted circular mean gradient bearing (its downslope aspect).
4. :mod:`.core` -- orchestrates the above across every footprint.

:mod:`building_height.roof_gradient` consumes this module's output to derive
per-part inclination and classify each roof's overall pitch pattern.
"""

from .core import roof_parts

__all__ = ["roof_parts"]
