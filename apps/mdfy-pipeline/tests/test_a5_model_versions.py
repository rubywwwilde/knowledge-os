"""SPEC-324, B1: the model label each role's endpoint reports is recorded at worker start; nothing else is."""
import io
import json
from types import SimpleNamespace

from memory_os import model_versions


def effective(origin="file"):
    providers = {
        "near": SimpleNamespace(locality="local", http=True, loopback=True, base_url="http://127.0.0.1:1/v1"),
        "far": SimpleNamespace(locality="cloud", http=True, loopback=False, base_url="https://cloud.invalid/v1"),
    }
    jobs = {
        "describe": SimpleNamespace(state="configured", provider="near", model="x"),
        "answer": SimpleNamespace(state="configured", provider="far", model="vendor/model-1"),
        "other": SimpleNamespace(state="off", provider=None, model=None),
    }
    return SimpleNamespace(providers=providers, jobs=jobs, origin=origin)


def opener_with(body):
    def opener(url, timeout):
        assert url == "http://127.0.0.1:1/v1/models"      # only the loopback endpoint is asked, and only for its list
        return io.BytesIO(json.dumps(body).encode())
    return opener


def test_a_local_role_takes_the_label_its_endpoint_lists_and_a_cloud_role_its_configured_model(tmp_path):
    labels = model_versions.record(effective(), tmp_path, opener_with({"data": [{"id": "local-model-7"}]}))
    assert labels["describe"] == {"version": "local-model-7", "reason": None}
    assert labels["answer"] == {"version": "vendor/model-1", "reason": None}
    assert "other" not in labels
    assert json.loads((tmp_path / model_versions.FILE).read_text()) == labels


def test_an_endpoint_that_does_not_answer_or_lists_an_address_is_unreported(tmp_path):
    def silent(url, timeout):
        raise OSError("down")
    assert model_versions.collect(effective(), silent)["describe"] == {"version": None, "reason": "endpoint_unreported"}
    odd = model_versions.collect(effective(), opener_with({"data": [{"id": "http://leak.invalid/x"}]}))
    assert odd["describe"]["version"] is None


def test_a_configuration_that_is_not_a_models_file_makes_no_connection(tmp_path):
    def forbidden(url, timeout):
        raise AssertionError("no connection may be made")
    labels = model_versions.collect(effective(origin="built_in"), forbidden)
    assert labels["describe"] == {"version": None, "reason": "not_checked"}
    assert labels["answer"]["version"] == "vendor/model-1"


def test_a_private_offline_run_makes_no_connection_even_to_a_loopback_endpoint():
    def forbidden(url, timeout):
        raise AssertionError("no connection may be made")
    labels = model_versions.collect(effective(), forbidden, environ={"MEMORY_OS_KWIZ_OFFLINE": "1"})
    assert labels["describe"] == {"version": None, "reason": "not_checked"}


def test_a_broken_or_redirecting_endpoint_leaves_the_role_unreported():
    import http.client
    from memory_os import model_versions

    def broken(url, timeout):
        raise http.client.IncompleteRead(b"")

    assert model_versions._listed("http://127.0.0.1:9", broken) is None
    handler = model_versions._NoRedirect()
    assert handler.redirect_request(None, None, 302, "Found", {}, "http://example.invalid/") is None
