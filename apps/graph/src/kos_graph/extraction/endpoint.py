"""SPEC-324, Amendment 1, C2: does the model's endpoint answer?

The request is the pipeline's one `model_endpoint.py` (standard library only), loaded by its path as `container_runtime.py` is, so
that the worker and the graph make the same request: one `GET <base_url>/models`, 3 seconds, no redirect, the body never read, a status
below 500 is an answer. When the file cannot be loaded the endpoint is taken as answering: the run's own model call then judges it.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

NAME = "kos_model_endpoint"


def path() -> Path:
    return Path(__file__).resolve().parents[4] / "mdfy-pipeline" / "src" / "memory_os" / "model_endpoint.py"


def load(where: Path | None = None):
    try:
        spec = importlib.util.spec_from_file_location(NAME, where or path())
        module = importlib.util.module_from_spec(spec)
        sys.modules[NAME] = module
        try:
            spec.loader.exec_module(module)
        except Exception:
            sys.modules.pop(NAME, None)
            return None
        return module if callable(getattr(module, "check", None)) else None
    except Exception:
        sys.modules.pop(NAME, None)
        return None


def check(base_url: str, **kwargs) -> str | None:
    """None when the endpoint answers (or the shared request cannot be loaded), else `endpoint_timeout`, `endpoint_error` or
    `endpoint_unreachable`."""
    module = sys.modules.get(NAME) or load()
    return None if module is None else module.check(base_url, **kwargs)
