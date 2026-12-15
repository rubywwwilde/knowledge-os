"""The two jobs and the key of search come from the instance's models file, through the pipeline's `model_config.py` (SPEC-067).

The module is loaded by its path beside this package, as `readers.py` loads the offline readers (DEC-067); nothing of it is
copied. Only `embed_job`, `rerank_job`, `answer_job` and `route_question_job` (when the module has them) and `resolve_key` are called, each with one dictionary built from this process's own
environment: `KOS_MODELS_CONFIG`, `SEARCH_EMBEDDING_MODEL` and `SEARCH_RERANKER_MODEL`, each when set and not empty. Nothing
here prints a key, a path or a variable name.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

from kos_search.jobs import REFUSAL, Secret

MODULE_NAME = "kos_search_model_config"
NAMES = ("KOS_MODELS_CONFIG", "SEARCH_EMBEDDING_MODEL", "SEARCH_RERANKER_MODEL")
UNLOADABLE = "model_config_unloadable"


def module_path() -> Path:
    return Path(__file__).resolve().parents[3] / "mdfy-pipeline" / "src" / "memory_os" / "model_config.py"


def load_module(path: Path | None = None):
    """The models module, or None when the file is missing, raises while it loads or lacks one of the three functions."""
    path = path or module_path()
    try:
        spec = importlib.util.spec_from_file_location(MODULE_NAME, path)
        if spec is None or spec.loader is None:
            return None
        module = importlib.util.module_from_spec(spec)
        sys.modules[MODULE_NAME] = module            # dataclasses look their module up here
        try:
            spec.loader.exec_module(module)
        except Exception:
            sys.modules.pop(MODULE_NAME, None)
            return None
        if not all(callable(getattr(module, name, None)) for name in ("embed_job", "rerank_job", "resolve_key")):
            sys.modules.pop(MODULE_NAME, None)
            return None
        return module
    except Exception:
        sys.modules.pop(MODULE_NAME, None)
        return None


def module_environment(env) -> dict:
    return {name: env[name] for name in NAMES if env.get(name)}


class Models:
    """What the module says for this child's environment, read once at the start (and `resolve_key` again on demand)."""

    def __init__(self, env=None, module=None, path: Path | None = None) -> None:
        env = os.environ if env is None else env
        self.environ = module_environment(env)
        self.given = bool(self.environ.get("KOS_MODELS_CONFIG"))
        self.module = module if module is not None else load_module(path)
        self.loadable = self.module is not None

    def answer(self, name: str):
        """The answer of `embed_job` / `rerank_job`: a dictionary, or None when the module cannot be loaded."""
        if not self.loadable:
            return None
        try:
            return getattr(self.module, f"{name}_job")(dict(self.environ))
        except Exception:
            return {"refused": "config_unreadable"}

    def answer_description(self):
        """The answer of the module's `answer_job` (SPEC-091): a dictionary; `model_not_configured` when the module has none;
        None when the module cannot be loaded."""
        if not self.loadable:
            return None
        function = getattr(self.module, "answer_job", None)
        if not callable(function):
            return {"refused": "model_not_configured"}
        try:
            return function(dict(self.environ))
        except Exception:
            return {"refused": "config_unreadable"}

    def route_description(self):
        """The answer of the module's `route_question_job` (SPEC-106): a dictionary; `model_not_configured` when the module has
        none; None when the module cannot be loaded."""
        if not self.loadable:
            return None
        function = getattr(self.module, "route_question_job", None)
        if not callable(function):
            return {"refused": "model_not_configured"}
        try:
            return function(dict(self.environ))
        except Exception:
            return {"refused": "config_unreadable"}

    def resolve(self, answer) -> tuple[Secret | None, str | None]:
        """(secret, None) or (None, refusal). Any other answer counts as `key_missing`."""
        if not self.loadable or not isinstance(answer, dict):
            return None, "key_missing"
        try:
            got = self.module.resolve_key(answer, dict(self.environ))
        except Exception:
            return None, "config_unreadable"
        if isinstance(got, dict):
            code = got.get("refused")
            return None, code if isinstance(code, str) and REFUSAL.fullmatch(code) else "key_missing"
        value = getattr(got, "value", None)
        try:
            text = value() if callable(value) else None
        except Exception:
            text = None
        return (Secret(text), None) if isinstance(text, str) and text else (None, "key_missing")
