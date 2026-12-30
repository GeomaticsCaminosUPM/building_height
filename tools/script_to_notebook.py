#!/usr/bin/env python3
"""Make the notebook of an example from its script, so both hold the same code.

Cells start with ``# %%`` or ``# %% [markdown]``. A commented magic (``# %pip install ...``) is active in the notebook.
The outputs of cells that did not change are kept.

Usage:
    python tools/script_to_notebook.py examples/height_methods_switzerland/height_methods_switzerland.py
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path


def cells(text: str) -> list[dict]:
    """Notebook cells of a script in the percent format."""
    found = []
    for block in re.split(r"^# %%", text, flags=re.M)[1:]:
        header, _, body = block.partition("\n")
        body = body.strip("\n")
        cell = {"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [], "id": f"cell-{len(found)}"}
        if "[markdown]" in header:
            body = re.sub(r"^# ?", "", body, flags=re.M)
            cell = {"cell_type": "markdown", "metadata": {}, "id": f"cell-{len(found)}"}
        else:
            body = re.sub(r"^(\s*)# (%\w+ )", r"\1\2", body, flags=re.M)
        found.append({**cell, "source": body.splitlines(keepends=True)})
    return found


def convert(script: Path) -> Path:
    """Write the notebook beside the script."""
    target = script.with_suffix(".ipynb")
    new = cells(script.read_text(encoding="utf-8"))
    if target.exists():
        old = {"".join(c["source"]): c for c in json.loads(target.read_text(encoding="utf-8"))["cells"] if c["cell_type"] == "code"}
        for cell in new:
            kept = old.get("".join(cell["source"]))
            if cell["cell_type"] == "code" and kept:
                cell.update(outputs=kept["outputs"], execution_count=kept["execution_count"])
    kernel = {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}, "language_info": {"name": "python"}}
    target.write_text(json.dumps({"cells": new, "metadata": kernel, "nbformat": 4, "nbformat_minor": 5}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return target


if __name__ == "__main__":
    for name in sys.argv[1:]:
        print(convert(Path(name)))
