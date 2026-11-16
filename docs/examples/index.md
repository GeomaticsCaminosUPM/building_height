# Examples

Each example is a folder under
[`examples/`](https://github.com/GeomaticsCaminosUPM/building_height/tree/main/examples)
with its own data, a notebook, a script and a README.

| Example | Content |
|---|---|
| [Drone DSM, Santo Domingo](drone_santo_domingo.ipynb) | Drone DSM → a DTM with each of the four methods → per-footprint heights, compared with GBA and a survey of floors |
| [`remote_heights/`](https://github.com/GeomaticsCaminosUPM/building_height/tree/main/examples/remote_heights) | Annotated config for the `building-height-remote` CLI |

## Drone DSM, Santo Domingo: results

Agreement of each height with the survey (802 buildings) and with GBA:

| Height | Spearman vs survey | Within ±1 floor | Median floor error | Implied floor height | Median \|diff\| vs GBA |
|---|---|---|---|---|---|
| `streets_height` | 0.834 | 79 % | 0.45 | 3.52 m | 3.24 m |
| `statistics_height` | 0.831 | 81 % | 0.45 | 3.76 m | 3.58 m |
| `buildings_height` | **0.835** | 81 % | **0.43** | 3.68 m | **3.17 m** |
| `global_height` | 0.825 | 78 % | 0.48 | 3.65 m | 3.51 m |
| `gba_height` | 0.416 | 43 % | 1.18 | 2.35 m | — |

- The four drone methods are equivalent within the survey's noise. `statistics`
  never gives an implausible height (< 1.5 m); `buildings` does for 17 buildings.
- GBA heights are ~3 m lower and agree poorly with the survey here.
