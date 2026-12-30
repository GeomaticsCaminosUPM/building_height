# Examples

| Example | Content |
|---|---|
| [`height_methods_switzerland.ipynb`](height_methods_switzerland/height_methods_switzerland.ipynb) | Ground methods, global elevation models and public building datasets against Swiss 0.5 m models. Also as a script, `height_methods_switzerland.py` |
| [`san_francisco_panama.ipynb`](san_francisco_panama/san_francisco_panama.ipynb) | Heights with their uncertainty from global data, against the mapped ones, in Panama City. Also as a script |
| [`remote_heights/`](remote_heights/) | Config for the `building-height-remote` command |

The notebooks download their data. Downloads go to the `data/` folder of each example and results to `data/results/`. Both are not in git.

An example with a script is edited in the script. This makes its notebook again.

```bash
python tools/script_to_notebook.py examples/height_methods_switzerland/height_methods_switzerland.py
```
