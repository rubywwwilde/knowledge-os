"""T-328 (SPEC-081 amendment 11, AC-73 to AC-78): the Harness profile names the instance's layer (`synthetic` or `owner`);
the `customer` layer stays refused; nothing is sent without a rule for the item's material, a ceiling and a verified
container; media on the owner layer goes to the Harness under transcript consent; the container check keeps one local
endpoint and every `docker` child runs on it; the ceiling is required under `owner` and kept per UTC day; the owner
layer's log holds counts and codes only. AC-79 is the module's whole suite, with the shared fixture of `conftest.py`.

Offline: invented models files of each layer written to a temporary folder (`fixtures/harness_a11/`), a scripted `docker`
on `PATH`, scripted workers and reviews, a spy in place of `run`. No container is started, no model, no network. The one
case against the real Docker of the machine skips when the pinned image is not there."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest

from host_vocabulary import check_line, load
from service_env import clean_environment
from memory_os import door_steps, harness_enrich, harness_worker, model_config
from memory_os.harness_broker import OPENROUTER_RECIPIENT
from memory_os.model_roles import ModelRoles
from memory_os.notes import split_note
from memory_os.speech.timeline import build_base

from test_docling_default import isolated_route  # noqa: F401
from test_harness_amendment10 import Trace, models_text, spy_run
from test_harness_amendment10_kinds import MEDIA_META, EPOCH, media_base, text_base

HERE = Path(__file__).resolve().parent
FIXTURES = HERE / "fixtures" / "harness_a11"
SRC = HERE.parent / "src"
MODEL = harness_enrich.MODEL
DIGEST, OTHER = "a" * 64, "b" * 64
ENDPOINT = "unix:///invented/docker.sock"
CAP = harness_worker.PILOT_CAP_ENV
PROFILE = "MEMORY_OS_DSH_PROFILE"


@pytest.fixture(autouse=True)
def a11_environment(isolated_route, monkeypatch):  # noqa: F811
    for name in (CAP, PROFILE, "DOCKER_HOST", "DOCKER_CONTEXT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(harness_worker, "PILOT_CHARGED", 0.)


# --- the invented models files -----------------------------------------------------------------------------------------------

def rule(material, layer, sources="all", listed=()):
    text = (f'[[egress]]\nto = "openrouter"\nlayers = ["{layer}"]\nmaterial = {json.dumps(list(material))}\n'
            f'sources = "{sources}"\n')
    if layer == "owner":
        text += f'models = ["{MODEL}"]\nrecorded = "invented consent for tests only"\n'
    if listed:
        text += "listed = [" + ", ".join(f'{{ sha256 = "{d}" }}' for d in listed) + "]\n"
    return text


def write_models(tmp_path, text, name="models.toml"):
    path = tmp_path / name
    path.write_text(text)
    path.chmod(0o600)
    return path


def roles_from(tmp_path, text):
    path = write_models(tmp_path, text)
    return ModelRoles.from_env({"KOS_MODELS_CONFIG": str(path), "STUB_KEY": "invented-key"})


def owner_models(rules=None, **options):
    return models_text(rules=rule(["text"], "owner") if rules is None else rules, layer="owner", **options)


def synthetic_models(rules=None, **options):
    return models_text(rules=rule(["text"], "synthetic") if rules is None else rules, **options)


def with_media(layer):
    return rule(["text"], layer) + rule(["transcripts"], layer)


def config_check(tmp_path, text):
    """`config check --json` of an invented file: (exit code, the report)."""
    path = write_models(tmp_path, text, "check.toml")
    done = subprocess.run([sys.executable, "-B", "-m", "memory_os.cli", "config", "check", "--config", str(path), "--json"],
                          cwd=SRC, capture_output=True, text=True, timeout=120,
                          env=clean_environment(STUB_KEY="invented-key", PYTHONPATH=str(SRC)))
    return done.returncode, json.loads(done.stdout)


def refused_with(roles, profile, expected, digest=DIGEST, material="text"):
    with pytest.raises(harness_enrich.HarnessFailure) as refusal:
        harness_enrich.authorize(roles, profile, digest, material)
    assert (refusal.value.reason, refusal.value.detail) == expected


# --- AC-73 · the profile must name the instance's layer, and the customer layer is refused -----------------------------------

def test_the_fixture_files_are_the_ones_the_tests_use():
    for name in ("owner_all.toml", "owner_listed.toml", "synthetic_all.toml", "customer_cloud.toml"):
        assert (FIXTURES / name).is_file(), name


def test_an_all_rule_admits_the_owner_profile_on_an_owner_file(tmp_path):
    roles = roles_from(tmp_path, owner_models())
    keys = harness_enrich.authorize(roles, "owner", DIGEST)
    assert keys.egress == "all" and keys.layer == "owner"


def test_a_listed_rule_admits_a_listed_digest_and_refuses_an_unlisted_one_on_the_owner_layer(tmp_path):
    roles = roles_from(tmp_path, owner_models(rule(["text"], "owner", "listed", [DIGEST])))
    keys = harness_enrich.authorize(roles, "owner", DIGEST)
    assert (keys.egress, keys.layer) == ("listed", "owner")
    refused_with(roles, "owner", ("egress_not_allowed", "source_refused"), OTHER)


def test_the_synthetic_profile_keeps_its_layer_in_the_keys(tmp_path):
    keys = harness_enrich.authorize(roles_from(tmp_path, synthetic_models()), "synthetic", DIGEST)
    assert (keys.egress, keys.layer) == ("all", "synthetic")


@pytest.mark.parametrize("profile", ["owner", "customer", "Owner", "", "other", None])
def test_a_profile_that_is_not_the_synthetic_layers_is_refused_before_any_job(tmp_path, profile):
    # No Harness job at all: a refusal naming a job would show that the jobs were read first.
    text = ('version = 1\n[instance]\nlayer = "synthetic"\n[providers.openrouter]\nprotocol = "chat-completions"\n'
            'locality = "cloud"\nbase_url = "https://openrouter.ai/api/v1"\nkey = { env = "STUB_KEY" }\n')
    refused_with(roles_from(tmp_path, text), profile, ("egress_not_allowed", "profile_refused"))


@pytest.mark.parametrize("profile", ["synthetic", "customer", "Owner", "", "other", None])
def test_a_profile_that_is_not_the_owner_layers_is_refused_before_any_job(tmp_path, profile):
    text = ('version = 1\n[instance]\nlayer = "owner"\n[providers.openrouter]\nprotocol = "chat-completions"\n'
            'locality = "cloud"\nbase_url = "https://openrouter.ai/api/v1"\nkey = { env = "STUB_KEY" }\n')
    refused_with(roles_from(tmp_path, text), profile, ("egress_not_allowed", "profile_refused"))


def test_a_customer_layer_file_with_the_harness_jobs_fails_the_configuration_and_every_profile_refuses_it(tmp_path):
    text = models_text(rules=rule(["text"], "customer"), layer="customer")
    code, report = config_check(tmp_path, text)
    assert code == 2 and report["valid"] is False
    assert "customer_layer_cloud" in {error["reason"] for error in report["errors"]}
    effective = model_config.load({"KOS_MODELS_CONFIG": str(write_models(tmp_path, text)), "STUB_KEY": "invented-key"},
                                  keys="skip")
    roles = SimpleNamespace(effective=effective, policy=None)
    for profile in ("synthetic", "owner", "customer", "", "other"):
        refused_with(roles, profile, ("egress_not_allowed", "profile_refused"))


def test_every_other_refusal_holds_on_the_owner_layer(tmp_path):
    refused_with(roles_from(tmp_path, owner_models(review=False)), "owner", ("model_not_configured", "harness_review"))
    other = "deepseek/deepseek-v4"
    extra = rule(["text"], "owner").replace(MODEL, other)
    refused_with(roles_from(tmp_path, owner_models(extra, model=other)), "owner", ("egress_not_allowed", "route_refused"))
    refused_with(roles_from(tmp_path, owner_models(base_url="https://other.example/api/v1")), "owner",
                 ("egress_not_allowed", "route_refused"))
    roles = roles_from(tmp_path, owner_models())
    roles.effective.keys.pop("openrouter")
    refused_with(roles, "owner", ("model_not_configured", "harness_generate"))


def test_the_owner_layers_media_rule_is_a_transcripts_rule(tmp_path):
    roles = roles_from(tmp_path, owner_models())
    refused_with(roles, "owner", ("egress_not_allowed", "source_refused"), material="transcripts")
    keys = harness_enrich.authorize(roles_from(tmp_path, owner_models(with_media("owner"))), "owner", DIGEST, "transcripts")
    assert (keys.egress, keys.layer) == ("all", "owner")


# --- AC-74 · nothing is sent without a rule, a ceiling and a verified container ----------------------------------------------

@pytest.mark.parametrize("rules", [rule(["pages"], "owner"), rule(["text"], "synthetic")])
def test_an_owner_file_whose_rules_cannot_match_the_harness_jobs_is_refused_by_the_configuration(tmp_path, rules):
    code, report = config_check(tmp_path, owner_models(rules))
    assert code == 2 and report["valid"] is False
    found = {(error["reason"], error["path"]) for error in report["errors"]}
    assert ("job_without_egress", "jobs.harness_generate.use") in found
    assert ("job_without_egress", "jobs.harness_review.use") in found


def scripted_docker(tmp_path, monkeypatch, *, context="unix", image="ok", delay=0, daemon=None):
    """A `docker` on PATH that logs each call (`DOCKER_HOST|DOCKER_CONTEXT|arguments`) and answers the check."""
    folder = tmp_path / "bin"
    folder.mkdir(exist_ok=True)
    log = tmp_path / "docker.log"
    script = folder / "docker"
    script.write_text(f"""#!/bin/bash
echo "$DOCKER_HOST|${{DOCKER_CONTEXT-unset}}|$*" >> "{log}"
case "$1 $2" in
  "context inspect")
    if [ "$FAKE_CONTEXT" = "tcp" ]; then host=tcp://10.0.0.1:2375; else host={ENDPOINT}; fi
    echo "[{{\\"Endpoints\\":{{\\"docker\\":{{\\"Host\\":\\"$host\\"}}}}}}]" ;;
  "version --format")
    # the real client prints nothing on standard output when the daemon cannot be reached
    if [ "$FAKE_DAEMON" = "down" ]; then echo "Cannot connect to the Docker daemon" >&2; exit 1; fi
    echo "27.0.0" ;;
  "image inspect")
    sleep {delay}
    case "$FAKE_IMAGE" in
      ok) echo '[{{"Id":"{harness_worker.IMAGE}","Os":"linux","Architecture":"arm64"}}]' ;;
      missing) echo '[]'; exit 1 ;;
      down) echo '[]'; exit 1 ;;
      other_id) echo '[{{"Id":"sha256:{"0" * 64}","Os":"linux","Architecture":"arm64"}}]' ;;
      other_os) echo '[{{"Id":"{harness_worker.IMAGE}","Os":"windows","Architecture":"arm64"}}]' ;;
      other_arch) echo '[{{"Id":"{harness_worker.IMAGE}","Os":"linux","Architecture":"amd64"}}]' ;;
      slow) exec sleep 20 ;;
    esac ;;
esac
exit 0
""")
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}:/usr/bin:/bin")
    monkeypatch.setenv("FAKE_CONTEXT", context)
    monkeypatch.setenv("FAKE_IMAGE", image)
    monkeypatch.setenv("FAKE_DAEMON", daemon or ("down" if image in ("down", "slow") else "up"))
    monkeypatch.setattr(harness_worker, "SANDBOX_ENDPOINT", None)
    return log


def calls_of(log):
    return [line.split("|", 2) for line in log.read_text().splitlines()] if log.exists() else []


def describe_text(tmp_path, monkeypatch, roles, profile, kind="text"):
    row = (text_base if kind == "text" else media_base)(tmp_path, monkeypatch)[0]
    calls = spy_run(monkeypatch)
    trace = Trace()
    instance = tmp_path / "instance"
    instance.mkdir(exist_ok=True)
    result = door_steps._describe_harness(row, roles, trace, 10**12, None, profile, str(instance))
    return result, trace, calls


def not_published(trace):
    [line] = trace.of("HARNESS_NOT_PUBLISHED")
    return line["reason"], line["harness_reason"]


def test_a_listed_rule_without_the_digest_refuses_the_text_item(tmp_path, monkeypatch):
    log = scripted_docker(tmp_path, monkeypatch)
    roles = roles_from(tmp_path, owner_models(rule(["text"], "owner", "listed", [OTHER])))
    monkeypatch.setenv(CAP, "2.00")
    result, trace, calls = describe_text(tmp_path, monkeypatch, roles, "owner")
    assert (result.outcome, result.reason) == ("skipped", "egress_not_allowed")
    assert not_published(trace) == ("egress_not_allowed", "source_refused")
    assert not calls and not calls_of(log)


def test_a_listed_entry_with_pages_refuses_the_text_item(tmp_path, monkeypatch):
    log = scripted_docker(tmp_path, monkeypatch)
    row = text_base(tmp_path, monkeypatch)[0]
    rules = (f'[[egress]]\nto = "openrouter"\nlayers = ["owner"]\nmaterial = ["text"]\nsources = "listed"\n'
             f'models = ["{MODEL}"]\nrecorded = "invented consent for tests only"\n'
             f'listed = [{{ sha256 = "{row["sha256"]}", pages = [1] }}]\n')
    roles = roles_from(tmp_path, owner_models(rules))
    calls = spy_run(monkeypatch)
    trace = Trace()
    result = door_steps._describe_harness(row, roles, trace, 10**12, None, "owner", str(tmp_path))
    assert (result.outcome, result.reason) == ("skipped", "egress_not_allowed")
    assert not_published(trace) == ("egress_not_allowed", "source_refused")
    assert not calls and not calls_of(log)


def test_media_with_a_text_rule_and_no_transcripts_rule_ends_speech_text_not_authorized(tmp_path, monkeypatch):
    log = scripted_docker(tmp_path, monkeypatch)
    monkeypatch.setenv(CAP, "2.00")
    result, trace, calls = describe_text(tmp_path, monkeypatch, roles_from(tmp_path, owner_models()), "owner", "media")
    assert (result.outcome, result.reason) == ("skipped", "speech_text_not_authorized")
    assert not_published(trace) == ("egress_not_allowed", "source_refused")
    assert not calls and not calls_of(log)


@pytest.mark.parametrize("what, expected", [
    ("job", ("model_not_configured", "harness_review")),
    ("route", ("egress_not_allowed", "route_refused")),
    ("key", ("model_not_configured", "harness_generate")),
])
def test_media_refused_by_authorize_for_another_reason_ends_speech_text_not_authorized(tmp_path, monkeypatch, what, expected):
    log = scripted_docker(tmp_path, monkeypatch)
    monkeypatch.setenv(CAP, "2.00")
    text = owner_models(with_media("owner"), review=what != "job",
                        base_url="https://other.example/api/v1" if what == "route" else "https://openrouter.ai/api/v1")
    roles = roles_from(tmp_path, text)
    if what == "key":
        roles.effective.keys.pop("openrouter")
    result, trace, calls = describe_text(tmp_path, monkeypatch, roles, "owner", "media")
    assert (result.outcome, result.reason) == ("skipped", "speech_text_not_authorized")
    assert not_published(trace) == expected
    assert not calls and not calls_of(log)


@pytest.mark.parametrize("kind", ["text", "media"])
def test_the_ceiling_unset_ends_skipped_model_not_configured_with_no_docker_call(tmp_path, monkeypatch, kind):
    log = scripted_docker(tmp_path, monkeypatch)
    roles = roles_from(tmp_path, owner_models(with_media("owner")))
    result, trace, calls = describe_text(tmp_path, monkeypatch, roles, "owner", kind)
    assert (result.outcome, result.reason) == ("skipped", "model_not_configured")
    assert not_published(trace) == ("model_not_configured", "pilot_cap_unset")
    assert not calls and not calls_of(log) and not trace.of("HARNESS_SANDBOX_CHECKED")


def test_the_ceiling_stays_optional_under_the_synthetic_profile(tmp_path, monkeypatch):
    roles = roles_from(tmp_path, synthetic_models())
    result, trace, calls = describe_text(tmp_path, monkeypatch, roles, "synthetic")
    assert len(calls) == 1
    assert not any(line.get("harness_reason") == "pilot_cap_unset" for line in trace.of("HARNESS_NOT_PUBLISHED"))


def test_the_profile_unset_and_no_enrich_text_ends_model_not_configured_and_the_harness_is_not_called(tmp_path, monkeypatch):
    roles = roles_from(tmp_path, owner_models())
    row = text_base(tmp_path, monkeypatch)[0]
    calls = spy_run(monkeypatch)
    called = []
    monkeypatch.setattr(door_steps, "_describe_harness", lambda *a, **k: called.append(a))
    result = door_steps.describe(row, roles, Trace(), 10**12, None, str(tmp_path))
    assert (result.outcome, result.reason) == ("skipped", "model_not_configured")
    assert not called and not calls


CHECKS = [
    ("docker_missing", {}),
    ("context_not_local", {"context": "tcp"}),
    ("context_not_local", {"host": "tcp://10.0.0.1:2375"}),
    ("context_not_local", {"host": "unix:///another/docker.sock"}),
    ("docker_unavailable", {"image": "down"}),
    ("image_missing", {"image": "missing"}),
    ("image_mismatch", {"image": "other_id"}),
    ("image_mismatch", {"image": "other_os"}),
    ("image_mismatch", {"image": "other_arch"}),
    ("docker_timeout", {"image": "slow"}),
]


def arrange(tmp_path, monkeypatch, check, options):
    log = scripted_docker(tmp_path, monkeypatch, context=options.get("context", "unix"), image=options.get("image", "ok"))
    if check == "docker_missing":
        empty = tmp_path / "empty"
        empty.mkdir()
        monkeypatch.setenv("PATH", str(empty))
    if "host" in options:
        monkeypatch.setenv("DOCKER_HOST", options["host"])
    monkeypatch.setattr(harness_worker, "SANDBOX_TIMEOUT", 2 if check == "docker_timeout" else 10)
    return log


@pytest.mark.parametrize("kind", ["text", "media"])
@pytest.mark.parametrize("check, options", CHECKS)
def test_each_refusal_of_the_container_check_ends_the_item_skipped_model_not_configured(tmp_path, monkeypatch, kind, check, options):
    log = arrange(tmp_path, monkeypatch, check, options)
    monkeypatch.setenv(CAP, "2.00")
    roles = roles_from(tmp_path, owner_models(with_media("owner")))
    result, trace, calls = describe_text(tmp_path, monkeypatch, roles, "owner", kind)
    assert (result.outcome, result.reason) == ("skipped", "model_not_configured")
    assert not_published(trace) == ("model_not_configured", "sandbox_unverified")
    assert trace.of("HARNESS_SANDBOX_CHECKED") == [{"outcome": "refused", "check": check, "layer": "owner"}]
    assert not calls
    assert all(call[2].split()[0] in {"context", "image", "version"} for call in calls_of(log))     # no run, no volume, nothing started
    assert harness_worker.SANDBOX_ENDPOINT is None                                       # a refusal is not kept


# --- AC-75 · media on the owner layer goes to the Harness under transcript consent --------------------------------------------

def effective_of(tmp_path, text):
    return roles_from(tmp_path, text).effective


def test_the_routes_follow_the_profile_and_the_layer(tmp_path):
    owner = effective_of(tmp_path, owner_models(with_media("owner")))
    synthetic = effective_of(tmp_path, synthetic_models(with_media("synthetic")))
    for profile in ("owner", "synthetic", "", "Owner", "other"):
        routes = model_config.describe_routes(owner, {PROFILE: profile})
        assert routes["text"] == "harness"
        assert routes["media"] == ("harness" if profile == "owner" else "none")
        routes = model_config.describe_routes(synthetic, {PROFILE: profile})
        assert routes == {"text": "harness", "media": "harness"}, profile             # SPEC-092's matrix, as before
    assert model_config.describe_routes(owner, {}) == {"text": "none", "media": "none"}
    assert model_config.describe_routes(synthetic, {}) == {"text": "none", "media": "none"}


def test_the_media_test_takes_the_profile_as_an_optional_argument(tmp_path):
    owner = effective_of(tmp_path, owner_models())
    synthetic = effective_of(tmp_path, synthetic_models())
    assert model_config.harness_media_allowed(synthetic) and model_config.harness_media_allowed(synthetic, "owner")
    assert not model_config.harness_media_allowed(owner) and not model_config.harness_media_allowed(owner, "synthetic")
    assert model_config.harness_media_allowed(owner, "owner")
    assert not model_config.harness_media_allowed(None, "owner")


def test_under_owner_on_a_synthetic_file_media_is_refused_profile_refused_with_no_docker_call(tmp_path, monkeypatch):
    log = scripted_docker(tmp_path, monkeypatch)
    monkeypatch.setenv(CAP, "2.00")
    monkeypatch.setenv(PROFILE, "owner")
    roles = roles_from(tmp_path, synthetic_models(with_media("synthetic")))
    row = media_base(tmp_path, monkeypatch)[0]
    spy_run(monkeypatch)
    trace = Trace()
    result = door_steps.describe(row, roles, trace, 10**12, None, str(tmp_path))
    assert (result.outcome, result.reason) == ("skipped", "speech_text_not_authorized")
    assert not_published(trace) == ("egress_not_allowed", "profile_refused")
    assert not calls_of(log)


def test_under_owner_on_an_owner_file_with_a_transcripts_rule_media_reaches_the_harness_as_whisper(tmp_path, monkeypatch):
    monkeypatch.setenv(CAP, "2.00")
    monkeypatch.setenv(PROFILE, "owner")
    roles = roles_from(tmp_path, owner_models(with_media("owner")))
    row = media_base(tmp_path, monkeypatch)[0]
    calls = spy_run(monkeypatch)
    trace = Trace()
    door_steps.describe(row, roles, trace, 10**12, None, str(tmp_path))
    [call] = calls
    assert call["options"]["reader"] == "whisper" and call["keys"].layer == "owner"
    assert not trace.of("HARNESS_NOT_PUBLISHED")[:1] or trace.of("HARNESS_NOT_PUBLISHED")[0]["reason"] != "profile_refused"


def test_without_a_transcripts_rule_the_owner_media_ends_speech_text_not_authorized_source_refused(tmp_path, monkeypatch):
    monkeypatch.setenv(CAP, "2.00")
    monkeypatch.setenv(PROFILE, "owner")
    roles = roles_from(tmp_path, owner_models())
    row = media_base(tmp_path, monkeypatch)[0]
    calls = spy_run(monkeypatch)
    trace = Trace()
    result = door_steps.describe(row, roles, trace, 10**12, None, str(tmp_path))
    assert (result.outcome, result.reason) == ("skipped", "speech_text_not_authorized")
    assert not_published(trace) == ("egress_not_allowed", "source_refused") and not calls


@pytest.mark.parametrize("profile", ["synthetic", "", "Owner"])
def test_under_another_profile_the_owner_files_media_takes_the_speech_guide(tmp_path, monkeypatch, profile):
    monkeypatch.setenv(PROFILE, profile)
    roles = roles_from(tmp_path, owner_models(with_media("owner")))
    row = media_base(tmp_path, monkeypatch)[0]
    harness = []
    monkeypatch.setattr(door_steps, "_describe_harness", lambda *a, **k: harness.append(a))
    result = door_steps.describe(row, roles, Trace(), 10**12, None, str(tmp_path))
    assert not harness and result is not None


# --- AC-76 · the container check and the frozen flags --------------------------------------------------------------------------

def test_a_verified_check_logs_once_and_the_process_does_not_check_again(tmp_path, monkeypatch):
    log = scripted_docker(tmp_path, monkeypatch)
    trace = Trace()
    for _ in range(3):
        assert harness_worker.sandbox_checked(trace, "owner") == ENDPOINT
    assert trace.of("HARNESS_SANDBOX_CHECKED") == [{"outcome": "verified", "check": "-", "layer": "owner"}]
    assert [c[2] for c in calls_of(log)] == ["context inspect", f"image inspect {harness_worker.IMAGE}"]
    assert calls_of(log)[1][0] == ENDPOINT                                  # the image is inspected at the verified endpoint


def test_four_threads_at_the_first_check_cause_one_check_and_one_log_line(tmp_path, monkeypatch):
    log = scripted_docker(tmp_path, monkeypatch, delay=.4)
    trace = Trace()
    errors = []

    def worker():
        try:
            harness_worker.sandbox_checked(trace, "owner")
        except Exception as error:               # pragma: no cover
            errors.append(error)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert not errors
    assert len(trace.of("HARNESS_SANDBOX_CHECKED")) == 1
    assert len([c for c in calls_of(log) if c[2].startswith("image inspect")]) == 1


def test_a_refusal_is_not_kept_and_the_next_item_checks_again(tmp_path, monkeypatch):
    log = scripted_docker(tmp_path, monkeypatch, image="down")
    trace = Trace()
    for _ in range(2):
        with pytest.raises(harness_worker.SandboxRefused):
            harness_worker.sandbox_checked(trace, "owner")
    assert len(trace.of("HARNESS_SANDBOX_CHECKED")) == 2
    monkeypatch.setenv("FAKE_IMAGE", "ok")
    assert harness_worker.sandbox_checked(trace, "owner") == ENDPOINT
    assert trace.of("HARNESS_SANDBOX_CHECKED")[-1]["outcome"] == "verified"


def drive_generate_and_review(monkeypatch):
    """Both entry points of the worker, against the scripted `docker`: they end in an error, and the scripted docker has
    seen every call they made, volume, setup, broker and cleanup calls included."""
    for call in (lambda: harness_worker.generate(view=b"VIEW", prompt="p", boundaries={}, key="k", recipient=OPENROUTER_RECIPIENT,
                                                 deadline=time.monotonic() + 5, cancelled=None, event=lambda *a, **k: None),):
        with pytest.raises(RuntimeError):
            call()


def test_every_docker_child_runs_on_the_verified_endpoint_without_a_context(tmp_path, monkeypatch):
    log = scripted_docker(tmp_path, monkeypatch)
    harness_worker.sandbox_checked(Trace(), "owner")
    # After the check: the scripted context moves to a tcp endpoint, and the process holds a context of its own.
    monkeypatch.setenv("FAKE_CONTEXT", "tcp")
    monkeypatch.setenv("DOCKER_CONTEXT", "elsewhere")
    monkeypatch.setenv("DOCKER_HOST", "tcp://10.0.0.1:2375")
    before = len(calls_of(log))
    drive_generate_and_review(monkeypatch)
    after = calls_of(log)[before:]
    assert len(after) >= 4
    assert {c[0] for c in after} == {ENDPOINT} and {c[1] for c in after} == {"unset"}
    verbs = {c[2].split()[0] for c in after}
    assert {"volume", "run"} <= verbs


def test_without_a_verified_endpoint_generate_and_review_make_no_docker_call(tmp_path, monkeypatch):
    log = scripted_docker(tmp_path, monkeypatch)
    for call in (lambda: harness_worker.generate(view=b"VIEW", prompt="p", boundaries={}, key="k", recipient=OPENROUTER_RECIPIENT,
                                                 deadline=time.monotonic() + 5, cancelled=None, event=lambda *a, **k: None),):
        with pytest.raises(RuntimeError, match="^harness_runtime_unavailable$"):
            call()
    assert not calls_of(log)


COMMON = ["run", "--rm", "-i", "--name", "N", "--pull", "never", "--platform", "linux/arm64", "--read-only", "--cap-drop", "ALL",
          "--security-opt", "no-new-privileges:true", "--log-driver", "none", "--memory", "1g", "--pids-limit", "100"]
TRUSTED = [*COMMON, "--user", "0:0", "--tmpfs", "/tmp:rw,nosuid,nodev,noexec,size=8m", "--mount",
           f"type=bind,src={harness_worker.BROKER},dst=/carrier.py,readonly", "--entrypoint", "python3"]
VERIFIED = {
    "setup": [*COMMON, "--network", "none", "--user", "0:0", "--mount", "type=volume,src=V,dst=/input", "--entrypoint",
              "/bin/sh", harness_worker.IMAGE, "-ec", "tar -xf - -C /input && chmod 0555 /input"],
    "broker": [*TRUSTED, "--mount", "type=volume,src=V,dst=/broker", harness_worker.IMAGE, "/carrier.py", "generation"],
    "worker": [*COMMON, "--network", "none", "--user", "1000:1000", "--workdir", "/work",
               "--tmpfs", "/work:rw,exec,nosuid,nodev,size=64m,uid=1000,gid=1000",
               "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=32m,uid=1000,gid=1000",
               "-e", "TMPDIR=/work", "-e", "DSH_HOME=/work/dsh", "-e", "HOME=/work/home",
               "-e", "DSH_TELEMETRY_MODE=DISABLED", "-e", "DEEPSEEK_API_KEY=local-transport-only",
               "-e", "KOS_WORKER_SECONDS=S",
               "--mount", "type=volume,src=V,dst=/broker,readonly", "--mount", "type=volume,src=V,dst=/work/inputs,readonly",
               "--entrypoint", "/bin/sh", harness_worker.IMAGE, "-ec", harness_worker.WORKER],
}


def normal(args):
    import re
    out = []
    for arg in args:
        arg = re.sub(r"src=mdfy-harness-[0-9a-f]{16}-[a-z]+", "src=V", arg)
        arg = re.sub(r"^KOS_WORKER_SECONDS=[1-9][0-9]*$", "KOS_WORKER_SECONDS=S", arg)
        out.append(re.sub(r"mdfy-harness[-a-z]*-[0-9a-f]{16}(?:-[a-z]+)?", "N", arg))
    return out


def test_the_container_flags_equal_the_verified_list(monkeypatch):
    from harness_support import FakePipe, fake_generate, good_worker_rows

    call = fake_generate(monkeypatch, good_worker_rows(), [
        {"event": "request", "request": 1, "charged_upper_usd": 0.01, "request_bytes": 9},
        {"event": "outcome", "request": 1, "charged_upper_usd": 0.001, "status": 200}])
    runs = []
    monkeypatch.setattr(harness_worker, "_run", lambda docker, args, *a, **k: runs.append(args) or 0)
    call()
    [setup] = [a for a in runs if "-ec" in a and any("tar -xf" in x for x in a)]
    assert normal(setup) == VERIFIED["setup"]
    broker = next(p.args for p in FakePipe.made if "generation" in p.args)
    worker = next(p.args for p in FakePipe.made if "generation" not in p.args)
    assert normal(broker) == VERIFIED["broker"]
    assert normal(worker) == VERIFIED["worker"]
    assert harness_worker.IMAGE == "sha256:5df36f2ac2f6dbcd1e5b5c3a2c9de0b865e4785bf4185a4f4067cfc6b9399228"


def test_the_real_docker_answers_verified_when_the_pinned_image_is_present(monkeypatch):
    docker = shutil.which("docker")
    if not docker:
        pytest.skip("no docker on this machine")
    for name in ("DOCKER_HOST", "DOCKER_CONTEXT"):
        monkeypatch.delenv(name, raising=False)
    try:
        found = subprocess.run([docker, "image", "inspect", harness_worker.IMAGE], capture_output=True, timeout=10)
    except subprocess.TimeoutExpired:
        pytest.skip("docker does not answer")
    if found.returncode != 0:
        pytest.skip("the pinned image is not on this machine")
    monkeypatch.setattr(harness_worker, "SANDBOX_ENDPOINT", None)
    trace = Trace()
    endpoint = harness_worker.sandbox_checked(trace, "owner")
    assert endpoint.startswith("unix://")
    assert trace.of("HARNESS_SANDBOX_CHECKED") == [{"outcome": "verified", "check": "-", "layer": "owner"}]


# --- AC-77 · the ceiling is required under owner and kept per UTC day -------------------------------------------------------

class Clock:
    def __init__(self, day):
        self.day = day

    def __call__(self):
        return self.day


def charged(limit, amount):
    """One reservation settled at `amount`."""
    with harness_worker._reserve(limit) as budget:
        budget.requests["r"] = amount
        budget.outcomes["r"] = amount


@pytest.fixture
def day(monkeypatch):
    clock = Clock("2026-12-08")
    monkeypatch.setattr(harness_worker, "_utc_day", clock)
    monkeypatch.setattr(harness_worker, "PILOT_DAY", None)
    return clock


def test_under_owner_with_the_variable_unset_reserve_itself_refuses(monkeypatch, day):
    monkeypatch.setenv(PROFILE, "owner")
    with pytest.raises(RuntimeError, match="^harness_budget_config$"):
        with harness_worker._reserve(.10):
            pytest.fail("a reservation was made")


def test_under_synthetic_with_the_variable_unset_no_total_is_kept(monkeypatch, day):
    monkeypatch.setenv(PROFILE, "synthetic")
    for _ in range(5):
        charged(.10, .10)
    assert harness_worker.PILOT_CHARGED == 0.


def test_under_owner_a_day_admits_up_to_the_ceiling_and_a_new_day_starts_from_zero(monkeypatch, day):
    monkeypatch.setenv(PROFILE, "owner")
    monkeypatch.setenv(CAP, "2.00")
    for _ in range(10):
        charged(.20, .20)
    assert harness_worker.PILOT_CHARGED == pytest.approx(2.00)
    with pytest.raises(RuntimeError, match="^harness_budget$"):
        with harness_worker._reserve(.10):
            pass
    day.day = "2026-12-09"
    charged(.20, .15)
    assert harness_worker.PILOT_CHARGED == pytest.approx(.15) and harness_worker.PILOT_DAY == "2026-12-09"


def test_a_reservation_settled_after_midnight_changes_the_new_days_total_by_nothing(monkeypatch, day):
    monkeypatch.setenv(PROFILE, "owner")
    monkeypatch.setenv(CAP, "2.00")
    with harness_worker._reserve(.20) as budget:
        budget.requests["r"] = .20
        budget.outcomes["r"] = .05
        day.day = "2026-12-09"
        charged(.20, .10)                       # the first reservation of the new day, inside the old one's settlement
    assert harness_worker.PILOT_CHARGED == pytest.approx(.10)


def test_under_synthetic_at_a_small_ceiling_a_scripted_midnight_does_not_reset_the_total(monkeypatch, day):
    monkeypatch.setenv(PROFILE, "synthetic")
    monkeypatch.setenv(CAP, "0.20")
    charged(.10, .10)
    charged(.10, .10)
    day.day = "2026-12-09"
    with pytest.raises(RuntimeError, match="^harness_budget$"):
        with harness_worker._reserve(.10):
            pass
    assert harness_worker.PILOT_CHARGED == pytest.approx(.20)


def test_two_threads_within_a_day_add_their_charges(monkeypatch, day):
    monkeypatch.setenv(PROFILE, "owner")
    monkeypatch.setenv(CAP, "2.00")
    barrier = threading.Barrier(2)

    def spend():
        for _ in range(20):
            barrier.wait() if False else None
            charged(.05, .03)

    threads = [threading.Thread(target=spend) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert harness_worker.PILOT_CHARGED == pytest.approx(40 * .03)


# --- AC-78 · the owner layer's log holds counts and codes only -------------------------------------------------------------

class Relay(Trace):
    """The trace of a describe step as the relay reads it: one line a block, checked against the host's key forms."""

    def __init__(self):
        super().__init__()
        self.lines = []
        self.data, self.forms = load()

    def __call__(self, importance, block, /, **facts):
        super().__call__(importance, block, **facts)
        details = " ".join(f"{key}={value}" for key, value in facts.items())
        self.lines.append(f"[IMP:{importance}][describe][{block}] operation={'a' * 32} {details}".rstrip())

    def problems(self):
        return [(line, p) for line in self.lines for p in check_line(line, self.data["keys"], self.forms, labels=True)]


MARK_TEXT, MARK_MEDIA = "a11m3f9c2e71b0d4", "a11m77ab05e9c3d1"
TITLE = "Quay lantern register"


def marked_text(tmp_path, monkeypatch):
    from memory_os import door_steps as steps
    from memory_os.routes import read_source_text
    data = (f"---\ntitle: {TITLE}\n---\n# Lantern heading {MARK_TEXT}\n\nThe lantern keeper logged {MARK_TEXT} on the quay.\n"
            f"The ferry was late on Tuesday.\n").encode()
    path = tmp_path / "source.md"
    path.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    source = read_source_text("text", str(path), digest)
    note = steps._note(source.markdown)
    row = {"kind": "text", "sha256": digest, "source": str(path), "epoch": EPOCH, "item_id": "i-a11-text",
           "note": json.dumps(note), "note_sha256": note["sha256"],
           "provenance": json.dumps({"epoch": EPOCH, "note_sha256": note["sha256"]})}
    return row, source.markdown


def marked_media(tmp_path, monkeypatch):
    segments = [(0, 3_000, f"The lantern keeper spoke {MARK_MEDIA}."), (3_000, 9_000, "The ferry leaves at nine.")]
    path = tmp_path / "talk.wav"
    data = b"invented audio bytes"
    path.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    markdown = build_base(digest, len(data), MEDIA_META, segments)
    note = door_steps._note(markdown)
    header = note["header"]
    row = {"kind": "media", "sha256": digest, "source": str(path), "epoch": EPOCH, "item_id": "i-a11-media",
           "note": json.dumps(note), "note_sha256": note["sha256"],
           "provenance": json.dumps({"epoch": EPOCH, "note_sha256": note["sha256"],
                                     "transcript_sha256": header["transcript_sha256"],
                                     "timeline_sha256": header["timeline_sha256"]})}
    return row, markdown


@pytest.mark.parametrize("kind, build, quotes, marker", [
    ("text", marked_text, ("The lantern keeper logged", "The ferry was late"), MARK_TEXT),
    ("media", marked_media, ("The lantern keeper spoke", "The ferry leaves at nine"), MARK_MEDIA),
])
def test_an_owner_run_logs_no_source_text_title_heading_prompt_or_key(tmp_path, monkeypatch, kind, build, quotes, marker):
    row, markdown = build(tmp_path, monkeypatch)
    body = split_note(markdown)[1]
    answers = [{"fields": {"doc_type": {"value": "document", "evidence": [quotes[0]]},
                           "summary": {"value": "A short note about the quay.", "evidence": [quotes[1]]}}},
               {"fields": {}, "changed": False}]
    prompts = []

    def generate(**kw):
        prompts.append(kw["prompt"])
        return answers.pop(0)

    monkeypatch.setattr(harness_enrich, "generate", generate)
    monkeypatch.setattr(harness_worker, "PILOT_CHARGED", 0.)
    scripted_docker(tmp_path, monkeypatch)
    monkeypatch.setattr(harness_worker, "SANDBOX_ENDPOINT", ENDPOINT)
    monkeypatch.setenv(CAP, "2.00")
    roles = roles_from(tmp_path, owner_models(with_media("owner")))
    instance = tmp_path / "instance"
    instance.mkdir()
    trace = Relay()
    result = door_steps._describe_harness(row, roles, trace, 10**12, None, "owner", str(instance))
    assert (result.outcome, result.reason) == ("done", "described"), trace.events[-4:]
    text = "\n".join(trace.lines)
    assert len(trace.lines) > 10
    for secret in (marker, TITLE, "Lantern heading", "invented-key", "The lantern keeper", "ferry", "STUB_KEY"):
        assert secret not in text, secret
    for prompt in prompts:
        assert prompt[:40] not in text
    assert trace.problems() == []
    assert "RELAY_DROPPED" not in text
    assert not (instance / "diagnostics").exists() and not list(instance.rglob("harness"))
    kept = trace.of("HARNESS_DIAGNOSTICS_KEPT")
    assert kept and all(row["files"] == 0 for row in kept)
    [verified] = trace.of("HARNESS_HANDOFF_VERIFIED")
    assert verified["layer"] == "owner" and verified["egress"] == "all"
    assert verified["reader"] == ("whisper" if kind == "media" else "text")
    assert not {"speech_timeline_version", "transcript_sha256", "timeline_sha256"} & set(result.note["header"])
