"""Load the pipeline's offline note readers by path. They are never copied or edited here.

The folder is `apps/mdfy-pipeline/scenarios` of the same repository, found from this file; `KOS_SEARCH_READERS_DIR` names
another one (tests only). The readers import `literal_rule` from their own folder, so the folder is on `sys.path` while they
load and is taken off after.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

_NAMES = {"compact": "compact_note_reader", "pdf": "pdf_note_reader", "speech": "speech_note_reader",
          "harness": "harness_note_reader"}
_LOADED: dict[str, object] = {}


def readers_dir() -> Path:
    given = os.environ.get("KOS_SEARCH_READERS_DIR")
    if given:
        return Path(given)
    return Path(__file__).resolve().parents[3] / "mdfy-pipeline" / "scenarios"


def load(name: str):
    """Load a pipeline note reader by name, raising ImportError or FileNotFoundError if unavailable."""
    if name in _LOADED:
        return _LOADED[name]
    folder = readers_dir()
    path = folder / f"{_NAMES[name]}.py"
    spec = importlib.util.spec_from_file_location(f"kos_search_reader_{name}", path)
    if spec is None or spec.loader is None:
        raise ImportError("reader_unloadable")
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(folder))
    try:
        spec.loader.exec_module(module)
    finally:
        try:
            sys.path.remove(str(folder))
        except ValueError:
            pass
    _LOADED[name] = module
    return module
