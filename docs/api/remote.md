# `building_height.remote`

Per-building heights without a local DSM: public sources (GBA, GHS-BUILT-H,
Copernicus GLO-30), calibrated against a real DSM in a reference city and
fused with inverse-variance weights. Requires the `remote` extra. CLI:
`building-height-remote` (example config in
[`examples/remote_heights/`](https://github.com/GeomaticsCaminosUPM/building_height/tree/main/examples/remote_heights)).

::: building_height.remote

## Configuration

::: building_height.remote.config

## Pipeline

::: building_height.remote.pipeline

::: building_height.remote.cli

::: building_height.remote.footprints

## Sources

::: building_height.remote.sources.gba

::: building_height.remote.sources.ghsl_built_h

::: building_height.remote.sources.copernicus_dsm

## Calibration

::: building_height.remote.calibration.reference

::: building_height.remote.calibration.error_model

::: building_height.remote.calibration.fusion

## Outputs and quality

::: building_height.remote.outputs

::: building_height.remote.quality
