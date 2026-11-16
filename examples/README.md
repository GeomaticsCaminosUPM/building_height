# Examples

One folder per example, each with its own data and a README.

| Example | Content |
|---|---|
| [`drone_santo_domingo/`](drone_santo_domingo/) | Drone DSM → four DTMs → building heights, compared with GBA and a survey of floors |
| [`remote_heights/`](remote_heights/) | Config for the `building-height-remote` CLI |

Layout of an example folder:

```text
<example>/
  README.md
  <example>.ipynb   notebook, rendered in the docs
  <example>.py      same pipeline as a script
  data/             inputs in git; data/_raw/ and data/_cache/ are not
  output/           results, not in git
```
