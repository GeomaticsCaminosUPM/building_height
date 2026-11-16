# Remote heights (no local DSM)

`config.yaml` is an annotated config for the `building-height-remote` CLI.
Point its placeholder paths at your own footprints, a cache folder and a
reference city with a real DSM, then:

```bash
uv sync --extra remote
uv run building-height-remote calibrate --config examples/remote_heights/config.yaml
uv run building-height-remote run --config examples/remote_heights/config.yaml
```

Every option is documented in `building_height.remote.config.CliConfig`.
