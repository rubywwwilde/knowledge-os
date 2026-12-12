"""SPEC-099 AC-16 (offline): the recipient and its key are fixed at start; an edit of the models file takes effect only at the next
load. Two declared-branch files on invented HTTPS hosts with keys K1 and K2; the broker's connection is patched to record."""
import hashlib
import time

from memory_os import harness_broker, harness_enrich, model_config
from memory_os.model_roles import ModelRoles
from test_harness_amendment10 import DIGEST
from test_model_config_go_acceptance import go_file

K1, K2 = "invented-key-one", "invented-key-two"


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def file_for(tmp_path, name, host, key):
    folder = tmp_path / name
    folder.mkdir()
    text = go_file(folder, "synthetic")
    (folder / "opencode.env").write_text(f"OPENCODE_API_KEY={key}\n")
    (folder / "opencode.env").chmod(0o600)
    return (text.replace("https://opencode.ai/inference/go/anthropic/v1", f"https://{host}/v1")
                .replace("https://opencode.ai/inference/go/openai/v1", f"https://{host}/openai/v1"))


def test_ac16_an_edit_after_the_load_changes_nothing_and_the_next_load_reaches_the_other_host_with_the_other_key(tmp_path, monkeypatch):
    loads = []
    original = model_config.load
    monkeypatch.setattr(model_config, "load", lambda *a, **k: (loads.append(1), original(*a, **k))[1])
    one, two = file_for(tmp_path, "one", "a.example", K1), file_for(tmp_path, "two", "b.example", K2)
    path = tmp_path / "models.toml"
    path.write_text(one)
    path.chmod(0o600)
    environ = {"KOS_MODELS_CONFIG": str(path)}

    recorded = []

    class Connection:
        def __init__(self, host, port, timeout=None):
            self.host = host

        def request(self, method, where, body, headers):
            recorded.append((self.host, sha(headers["Authorization"])))

        def getresponse(self):
            return None

        def close(self):
            pass

    monkeypatch.setattr(harness_broker.http.client, "HTTPSConnection", Connection)

    def describe(roles):
        keys = harness_enrich.authorize(roles, "synthetic", DIGEST)
        harness_broker._request(keys[0], b"{}", time.monotonic() + 5, keys.recipient, "11111111-2222-3333-4444-555555555555")
        return keys

    roles = ModelRoles.from_env(environ)                       # the start's one load
    first = describe(roles)
    path.write_text(two)                                       # the file is replaced in place; no new load
    second = describe(roles)
    assert loads == [1]                                        # never on an `authorize` call
    assert (first.recipient["host"], second.recipient["host"]) == ("a.example", "a.example")
    assert tuple(first) == tuple(second) == (K1, K1)
    restarted = ModelRoles.from_env(environ)                   # a restart's load
    third = describe(restarted)
    assert loads == [1, 1] and third.recipient["host"] == "b.example" and tuple(third) == (K2, K2)
    assert recorded == [("a.example", sha("Bearer " + K1)), ("a.example", sha("Bearer " + K1)), ("b.example", sha("Bearer " + K2))]
