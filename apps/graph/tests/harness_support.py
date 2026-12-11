"""Shared stand of the Harness route tests (SPEC-096): the models file, the stand fixture, and answers as the agent writes them."""

import json

import pytest

from conftest import write_stand_models
from extraction_support import link, obj, value
from test_extraction_cli import CID, QUOTE, URL, NoteLake, last, run

HARNESS_MODELS = (
    'version = 1\n[instance]\nlayer = "synthetic"\n'
    '[providers.openrouter]\nprotocol = "chat-completions"\nlocality = "cloud"\nbase_url = "https://openrouter.ai/api/v1"\n'
    'key = { env = "INVENTED_KEY_VAR" }\n'
    '[jobs.extract_graph]\nuse = ["openrouter:deepseek/deepseek-v4.1-flash"]\n'
    '[jobs.extract_graph_harness]\nuse = ["openrouter:deepseek/deepseek-v4.1-flash"]\n'
    '[jobs.extract_graph_harness.request]\nprovider = { order = ["wafer", "deepinfra"], allow_fallbacks = false }\n'
    '[[egress]]\nto = "openrouter"\nlayers = ["synthetic"]\nmaterial = ["text"]\nsources = "all"\n')

Q2 = '(the "Client")'


def items(*rows, changed=None) -> str:
    body = {"items": list(rows)}
    if changed is not None:
        body["changed"] = changed
    return json.dumps(body, ensure_ascii=False)


def good(*extra) -> str:
    """A draft: two organisations and a link, as the agent writes it."""
    return items(obj("o1", "organization", "Kestrel Shelving Ltd", QUOTE), obj("o2", "organization", "Brightwater Ltd", Q2),
                 link("l1", "mentioned_in", "o1", "C-NOTE", QUOTE), *extra)


@pytest.fixture
def stand(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    monkeypatch.setenv("KOS_MODELS_CONFIG", write_stand_models(tmp_path, HARNESS_MODELS, "harness-models.toml"))
    lake = NoteLake()
    data = str(tmp_path / "s")
    assert run(["lake", "mark-test", "--url", URL, "--data", data, "--new-empty-lake"], lake, capsys)[0] == 0
    assert run(["owner", "--data", data, "--name", "Owner Invented", "--alias", "I"], lake, capsys)[0] == 0
    return lake, data, tmp_path


def write(tmp_path, name: str, text: str) -> str:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return str(path)


def process(lake, data, capsys, tmp_path, answers: dict, *more, cap="0.5"):
    """`process --route harness` as a checking run: `answers` maps a pass number to its answer text, or to a list of parts."""
    args = []
    if not answers:                      # a checking run with no answer for any pass: a file for the second look keeps it a checking run
        args += ["--answer-file", f"second_look:{write(tmp_path, 'second.json', '{}')}"]
    for number, text in sorted(answers.items()):
        for k, part in enumerate(text if isinstance(text, list) else [text]):
            args += ["--answer-file", f"{number}:{write(tmp_path, f'a{number}-{k}.json', part)}"]
    return run(["process", "--data", data, "--mcp", URL, "--test-lake", "--route", "harness", "--spend-cap", cap, "--content-id", CID,
                "--today", "2027-02-01", *args, *more], lake, capsys)


def events(err: str, name: str) -> list:
    """The fields of every `name` event of the log, as dicts."""
    rows = []
    for line in err.splitlines():
        if f"[{name}]" in line:
            rows.append(dict(part.split("=", 1) for part in line.split(" ") if "=" in part))
    return rows
