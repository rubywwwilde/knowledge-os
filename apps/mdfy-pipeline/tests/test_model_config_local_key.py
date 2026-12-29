"""A key on a local provider on loopback (SPEC-064, fifth amendment of 2026-12-04). Invented files and key values
only, under a temporary directory; every stub runs on loopback inside the test; no model call, no cost."""

import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from memory_os import cli, model_config
from memory_os.model_config import ResolvedKey, extract_graph_job, resolve_key
from memory_os.model_roles import ModelError, ModelRoles
from test_model_config import HEAD, WHISPER, load, reasons, write

KEY = "invented-local-qwen-key"
GRAPH_LOCAL_JOB = '[jobs.extract_graph]\nuse = ["mac_llm:local-model"]\n'


def key_file(tmp_path, name="local-qwen.env", var="LOCAL_QWEN_API_KEY", value=KEY, mode=0o600):
    path = tmp_path / name
    path.write_text(f"{var}={value}\n")
    path.chmod(mode)
    return path


def local(url="http://127.0.0.1:9001/v1", key=None):
    text = ('[providers.mac_llm]\nprotocol = "chat-completions"\nlocality = "local"\n'
            f'base_url = "{url}"\n')
    return text + (f"key = {key}\n" if key else "")


def file_ref(path, var="LOCAL_QWEN_API_KEY"):
    return f'{{ file = "{path}", var = "{var}" }}'


def cloud(key, url="https://api.example.invalid/v1"):
    return ('[providers.openrouter]\nprotocol = "chat-completions"\nlocality = "cloud"\n'
            f'base_url = "{url}"\nkey = {key}\n')


# ---- (1), (2): accepted --------------------------------------------------------------------------------------------


@pytest.mark.parametrize("url", ["http://127.0.0.1:9001/v1", "http://[::1]:9001/v1", "https://127.0.0.1/v1"])
def test_a_keyed_local_provider_on_loopback_is_accepted_and_the_check_says_so(tmp_path, capsys, monkeypatch, url):
    path = key_file(tmp_path)
    text = HEAD + local(url, file_ref(path)) + '[jobs.harness_generate]\nuse = ["mac_llm:m"]\n'
    config = write(tmp_path, text)
    monkeypatch.delenv("KOS_MODELS_CONFIG", raising=False)
    assert cli.main(["config", "check", "--config", config, "--json"]) == 0
    answer = json.loads(capsys.readouterr().out)
    row = next(r for r in answer["jobs"] if r["job"] == "harness_generate")
    assert (row["locality"], row["egress"], row["key_source"], row["key"]) == ("local", "local", "file", "found")
    assert answer["nothing_leaves"] is True
    assert cli.main(["config", "check", "--config", config]) == 0
    words = capsys.readouterr().out
    assert "stays here" in words and "key from file: found" in words and "Nothing leaves this Mac." in words


# ---- (3), (4): refused ---------------------------------------------------------------------------------------------


def test_a_keyed_local_provider_off_loopback_or_a_keyed_runtime_is_refused(tmp_path):
    path = key_file(tmp_path)
    eff = load(tmp_path, HEAD + local("https://api.example.invalid/v1", file_ref(path)))
    assert ("local_provider_not_loopback", "providers.mac_llm.base_url", None) in reasons(eff)
    assert ("key_on_local_provider", "providers.mac_llm.key", None) in reasons(eff)
    runtime = WHISPER.replace("/Users/USER/w.bin", str(tmp_path / "w.bin")) + f"key = {file_ref(path)}\n"
    assert ("key_on_local_provider", "providers.whisper_local.key", None) in reasons(load(tmp_path, HEAD + runtime))


def test_localhost_stays_refused_as_before(tmp_path):
    path = key_file(tmp_path)
    eff = load(tmp_path, HEAD + local("http://localhost:9001/v1", file_ref(path)))
    assert [r for r, _, _ in reasons(eff)] == ["endpoint_invalid"]
    eff = load(tmp_path, HEAD + local("https://localhost:9001/v1", file_ref(path)))
    assert ("local_provider_not_loopback", "providers.mac_llm.base_url", None) in reasons(eff)
    assert ("key_on_local_provider", "providers.mac_llm.key", None) in reasons(eff)


# ---- (5): the same reference as a cloud provider -------------------------------------------------------------------


def clash(tmp_path, cloud_key, local_key):
    eff = load(tmp_path, HEAD + cloud(cloud_key) + local(key=local_key))
    return reasons(eff)


KEY_ON_LOCAL = [("key_on_local_provider", "providers.mac_llm.key", None)]


def test_the_key_a_cloud_provider_references_cannot_be_given_to_a_local_one(tmp_path):
    shared = key_file(tmp_path, "shared.env", "OPENROUTER_API_KEY")
    same = file_ref(shared, "OPENROUTER_API_KEY")
    assert clash(tmp_path, same, same) == KEY_ON_LOCAL
    assert clash(tmp_path, '{ env = "OPENAI_API_KEY" }', '{ env = "OPENAI_API_KEY" }') == KEY_ON_LOCAL
    keychain = '{ keychain = { service = "svc", account = "acct" } }'
    assert clash(tmp_path, keychain, keychain) == KEY_ON_LOCAL
    folder = str(shared.parent)
    for spelled in (f"{folder}/./shared.env", f"{folder}//shared.env", f"{folder.upper()}/SHARED.ENV"):
        assert clash(tmp_path, same, file_ref(spelled, "OPENROUTER_API_KEY")) == KEY_ON_LOCAL


def test_the_launchers_cloud_key_names_are_refused_with_no_cloud_provider_to_compare(tmp_path):
    assert model_config.CLOUD_KEY_NAMES == {"OPENAI_API_KEY", "OPENROUTER_API_KEY", "OPENCODE_API_KEY"}
    own = key_file(tmp_path, "own.env", "OPENAI_API_KEY")
    for reference in ('{ env = "OPENAI_API_KEY" }', '{ env = "OPENROUTER_API_KEY" }',
                      file_ref(own, "OPENAI_API_KEY")):
        assert reasons(load(tmp_path, HEAD + local(key=reference))) == KEY_ON_LOCAL


def test_an_env_name_equals_a_file_var_of_a_cloud_provider(tmp_path):
    shared = key_file(tmp_path, "shared.env", "STUB_SHARED")
    assert clash(tmp_path, file_ref(shared, "STUB_SHARED"), '{ env = "STUB_SHARED" }') == KEY_ON_LOCAL
    # the other way round, the stricter reading (a departure recorded in the build notes)
    assert clash(tmp_path, '{ env = "STUB_SHARED" }', file_ref(shared, "STUB_SHARED")) == KEY_ON_LOCAL


def test_the_same_file_with_another_var_is_accepted(tmp_path):
    shared = tmp_path / "shared.env"
    shared.write_text("OPENROUTER_API_KEY=invented-a\nLOCAL_QWEN_API_KEY=invented-b\n")
    shared.chmod(0o600)
    assert clash(tmp_path, file_ref(shared, "OPENROUTER_API_KEY"), file_ref(shared, "LOCAL_QWEN_API_KEY")) == []


# ---- (6): the key file ----------------------------------------------------------------------------------------------


def test_the_key_file_must_be_safe_and_is_found(tmp_path):
    path = key_file(tmp_path)
    text = HEAD + local(key=file_ref(path)) + '[jobs.harness_generate]\nuse = ["mac_llm:m"]\n'
    eff = load(tmp_path, text, keys="resolve")
    assert eff.valid and eff.key_state["mac_llm"] == ("file", "found") and eff.keys["mac_llm"] == KEY
    path.chmod(0o644)
    eff = load(tmp_path, text, keys="resolve")
    assert eff.valid and not eff.keys and model_config.waiting_key(eff, "mac_llm") == "key_file_unsafe"


# ---- (7): env names and serve ---------------------------------------------------------------------------------------


def test_an_env_key_enters_env_names_and_is_waited_for_without_it(tmp_path, capsys, monkeypatch):
    text = HEAD + local(key='{ env = "LOCAL_QWEN_API_KEY" }') + '[jobs.harness_generate]\nuse = ["mac_llm:m"]\n'
    config = write(tmp_path, text)
    monkeypatch.delenv("KOS_MODELS_CONFIG", raising=False)
    monkeypatch.delenv("LOCAL_QWEN_API_KEY", raising=False)
    assert cli.main(["config", "check", "--config", config, "--json", "--defer-env-keys"]) == 0
    out = capsys.readouterr().out
    answer = json.loads(out)
    assert answer["env_names"] == ["LOCAL_QWEN_API_KEY"]
    # (10) the name appears in JSON only under env_names, and in the words nowhere
    assert out.count("LOCAL_QWEN_API_KEY") == 1
    assert all("LOCAL_QWEN_API_KEY" not in json.dumps(row) for row in answer["jobs"])
    assert cli.main(["config", "check", "--config", config, "--defer-env-keys"]) == 0
    assert "LOCAL_QWEN_API_KEY" not in capsys.readouterr().out
    assert cli.main(["config", "check", "--config", config]) == 0      # without the deferral: it is not here, and the words name it
    assert ("WAITING for a key, mac_llm: variable LOCAL_QWEN_API_KEY (key_missing); jobs: harness_generate. "
            "Set it and start the app again.") in capsys.readouterr().out
    roles = ModelRoles.from_env({"KOS_MODELS_CONFIG": config})
    assert model_config.waiting_key(roles.effective, "mac_llm") == "key_missing"


def test_the_check_holds_neither_path_nor_var_nor_value_for_a_file_key(tmp_path, capsys, monkeypatch):
    path = key_file(tmp_path, "local-qwen.env", "LOCAL_QWEN_API_KEY")
    config = write(tmp_path, HEAD + local(key=file_ref(path)) + '[jobs.harness_generate]\nuse = ["mac_llm:m"]\n')
    monkeypatch.delenv("KOS_MODELS_CONFIG", raising=False)
    for flags in ([], ["--json"]):
        assert cli.main(["config", "check", "--config", config, *flags]) == 0
        out = capsys.readouterr().out
        for forbidden in (KEY, "LOCAL_QWEN_API_KEY", "local-qwen", str(tmp_path), "127.0.0.1"):
            assert forbidden not in out


# ---- (8): exactly one Authorization header per request --------------------------------------------------------------


class CountingStub:
    """Records, per request, how many `Authorization` headers came and the SHA-256 of the first value."""

    def __init__(self):
        self.records = []
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length", "0")))
                values = self.headers.get_all("Authorization") or []
                stub.records.append({"path": self.path, "count": len(values),
                                     "sha": hashlib.sha256(values[0].encode()).hexdigest() if values else "none"})
                self.send_response(503)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()

    @property
    def port(self):
        return self.server.server_port


def ask(tmp_path, port, key):
    text = HEAD + local(f"http://127.0.0.1:{port}/v1", key) + '[jobs.read_pages]\nuse = ["mac_llm:m"]\n'
    roles = ModelRoles.from_env({"KOS_MODELS_CONFIG": write(tmp_path, text)})
    with pytest.raises(ModelError):
        roles.page_role.ask("system", "invented markdown", {"type": "object"}, 5)
    return roles


def test_one_authorization_header_per_request_and_none_without_a_key(tmp_path):
    path = key_file(tmp_path)
    with CountingStub() as stub:
        roles = ask(tmp_path, stub.port, file_ref(path))
        assert roles.page_role.key == KEY
        assert stub.records and all(r["count"] == 1 and r["path"] == "/v1/chat/completions" for r in stub.records)
        assert {r["sha"] for r in stub.records} == {hashlib.sha256(f"Bearer {KEY}".encode()).hexdigest()}
        stub.records.clear()
        ask(tmp_path, stub.port, None)
        assert stub.records and all(r["count"] == 0 and r["sha"] == "none" for r in stub.records)




# ---- (9): resolve_key ------------------------------------------------------------------------------------------------


def test_resolve_key_gives_a_keyed_local_providers_key_and_not_an_unkeyed_ones(tmp_path):
    path = key_file(tmp_path)
    environ = {"KOS_MODELS_CONFIG": write(tmp_path, HEAD + local(key=file_ref(path)) + GRAPH_LOCAL_JOB)}
    answer = resolve_key(extract_graph_job(environ), environ)
    assert isinstance(answer, ResolvedKey) and repr(answer) == "<key>" and str(answer) == "<key>"
    assert answer.value() == KEY
    bare = {"KOS_MODELS_CONFIG": write(tmp_path, HEAD + local() + GRAPH_LOCAL_JOB, name="bare.toml")}
    assert resolve_key(extract_graph_job(bare), bare) == {"refused": "key_not_referenced"}
