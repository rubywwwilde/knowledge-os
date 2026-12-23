import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

# SPEC-069 amendment 28, revision 2: a checking run (`--answer-file`, `--answer-dir`) asks step 1's job question and the egress question
# as a real run does, so every test that drives one needs the stand's models file: an `extract_graph` job and a `text` egress rule for
# the `synthetic` layer with `sources = "all"` (nothing is filtered, every outcome is the one written before the amendment). The file is
# the one place consent is declared; a test that needs another file, or none, sets or removes `KOS_MODELS_CONFIG` itself.
STAND_MODELS = (
    'version = 1\n[instance]\nlayer = "synthetic"\n'
    '[providers.openai]\nprotocol = "chat-completions"\nlocality = "cloud"\nbase_url = "https://api.openai.com/v1"\n'
    'key = { env = "INVENTED_KEY_VAR" }\n'
    '[jobs.extract_graph]\nuse = ["openai:gpt-6.1-terra"]\n'
    '[[egress]]\nto = "openai"\nlayers = ["synthetic"]\nmaterial = ["text"]\nsources = "all"\n')


def write_stand_models(directory, text: str = STAND_MODELS, name: str = "stand-models.toml") -> str:
    path = Path(directory) / name
    path.write_text(text)
    path.chmod(0o600)
    return str(path)


@pytest.fixture(autouse=True)
def stand_models_file(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("KOS_MODELS_CONFIG", write_stand_models(tmp_path_factory.mktemp("stand-models")))


# SPEC-096 amendment (m), m2.4 (T-127): the first pass of a Harness command sweeps what an earlier process left, through `HarnessRoute.sweeper` (by
# default `runner.sweep_leftovers`, which lists and removes real containers). No test reaches the real Docker unless it means to: this double stands
# in for the default and counts nothing. A test of the sweep sets `route.sweeper` itself (the real function is `REAL_SWEEPER` below, kept at import).
from kos_graph import log as _log  # noqa: E402
from kos_graph.harness import runner as _runner  # noqa: E402

REAL_SWEEPER = getattr(_runner, "sweep_leftovers", None)
SWEEP_CALLS = []


@pytest.fixture(autouse=True)
def isolated_log_state(monkeypatch):
    # A quiet command in one test must not silence the next test's relay.
    monkeypatch.setattr(_log, "_STATE", _log._STATE.copy())


@pytest.fixture(autouse=True)
def no_real_sweep(monkeypatch):
    SWEEP_CALLS.clear()

    def sweep(instance, start):
        SWEEP_CALLS.append((instance, start))
        return {"containers": 0, "volumes": 0, "failed": 0, "reason": "-"}
    monkeypatch.setattr(_runner, "sweep_leftovers", sweep, raising=False)


@pytest.fixture(autouse=True)
def model_endpoint_answers(monkeypatch):
    """SPEC-324, Amendment 1, C2: a live local model's endpoint is asked before the first note. No test reaches a real one: the stand's
    answers unless a test sets `endpoint.check` itself."""
    from kos_graph.extraction import endpoint
    monkeypatch.setattr(endpoint, "check", lambda base_url, **_: None)
