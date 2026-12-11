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
