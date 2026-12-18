# Examples

One folder per example, each with its own data and a README.

| Example | Content |
|---|---|
| [`san_francisco_panama.ipynb`](san_francisco_panama.ipynb) | Remote heights of the Panama City example area |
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
