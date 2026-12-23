"""Step 1 of the Harness route (SPEC-089 "Configuration and the first profile"): the job `extract_graph_harness`, its key, and the egress
question for it. The direct job `extract_graph` stays required (it serves the second look) and is configured by `model.configure`."""

from __future__ import annotations

from kos_graph import log
from kos_graph.extraction import model as model_mod
from kos_graph.harness import pins

JOB = "extract_graph_harness"


def _base(environ: dict) -> dict:
    return {model_mod.CONFIG_VARIABLE: environ[model_mod.CONFIG_VARIABLE]} if environ.get(model_mod.CONFIG_VARIABLE) else {}


def _same_place(recipient: dict, base_url) -> bool:
    """The recipient's host and path are the job's `base_url` (both read the one load, so a mismatch is a defect, never a state)."""
    from urllib.parse import urlsplit
    try:
        parts = urlsplit(base_url or "")
    except ValueError:
        return False
    return parts.hostname == recipient.get("host") and parts.path.rstrip("/") + "/messages" == recipient.get("path")


LOCAL_WITHOUT_KEY = "local-model-without-key"


class _PlaceholderKey:
    """What a setup holds in place of a key for a local server that takes none: `value()` like a real key, a word that prints as no secret."""

    def value(self):
        return LOCAL_WITHOUT_KEY

    def __repr__(self):
        return "<no key>"


def configure(environ: dict, *, injected: bool, module=None) -> model_mod.Setup:
    """The job and, for a real run, its key; raises `ConfigRefused(reason)`: `model_not_configured` (or the file's own reason),
    `harness_route_refused`, `harness_profile_refused` (a layer other than `synthetic`), `key_missing` and the like."""
    module = module or model_mod.load_module()
    if module is None:
        raise model_mod.ConfigRefused("config_unreadable")
    base = _base(environ)
    # One load of the file answers the Harness job, its recipient and the second look's job (SPEC-096 amendment (j), j1).
    loaded = module.graph_harness_route(dict(base), JOB)
    job = loaded["job"]
    if "refused" in job:
        raise model_mod.ConfigRefused(job["refused"])
    # The route is the pinned OpenRouter one or the declared one, by the rule the pipeline shares.
    recipient = loaded["recipient"]
    if ("refused" in recipient or recipient.get("provider") != job.get("provider") or recipient.get("model") != job.get("model")
            or not _same_place(recipient, job.get("base_url"))):
        raise model_mod.ConfigRefused("harness_route_refused")
    direct = loaded["direct"]                                  # required: the second look's job
    if "refused" in direct:
        raise model_mod.ConfigRefused(direct["refused"])
    if job.get("layer") not in ("synthetic", "owner"):
        raise model_mod.ConfigRefused("harness_profile_refused")
    if injected:
        return model_mod.Setup(job, None, job["model"], "-", job["layer"], job.get("base_url") or "", module, dict(base), recipient)
    given = dict(base)
    name = job.get("key_env")
    if name and environ.get(name):
        given[name] = environ[name]
    key = module.resolve_key(job, given)
    local = recipient.get("free") is True      # a model on this Mac's loopback (SPEC-064 seventh amendment)
    if isinstance(key, dict) and local and key.get("refused") == "key_not_referenced":
        key = _PlaceholderKey()               # a local server that takes no key: the broker's bearer is ignored
    if isinstance(key, dict):
        raise model_mod.ConfigRefused(key.get("refused", "key_missing"))
    host = recipient["host"] if local else model_mod.https_host(job.get("base_url"))
    if host is None:
        raise model_mod.ConfigRefused("base_url_not_https")
    return model_mod.Setup(job, key, job["model"], host, job["layer"], job["base_url"], module, dict(base), recipient)


def same_jobs(harness: model_mod.Setup, direct: model_mod.Setup) -> bool:
    """Whether the two jobs name the same provider and model (one egress question then serves both)."""
    return harness.job.get("provider") == direct.job.get("provider") and harness.model == direct.model


def egress_check(setup: model_mod.Setup, content_id: str, also=(), run: str | None = None, injected: bool = False,
                 material: str = "text", counting: bool = False) -> tuple:
    """`(reason or None, answer)`: the question of `model.egress_check` for the Harness job (the same answer shapes, logged as job `extract_graph_harness`)."""
    try:
        pairs = {(d if isinstance(d, str) else d[0]): ("text" if isinstance(d, str) else d[1]) for d in also}
        answer = setup.module.extract_graph_allows(setup.job, content_id.split(":", 1)[-1], dict(setup.environ), material, pairs, JOB)
    except Exception:
        answer = {"refused": "config_unreadable"}
    if answer.get("allowed") is True:
        if counting:
            return None, answer
        judged = answer.get("also") or {}
        log.event(7, "model", "EGRESS_DECIDED", run=run, job=JOB, provider=setup.job.get("provider"), model=setup.model,
                  material=material, scope=answer.get("scope"), also_allowed=sum(1 for v in judged.values() if v),
                  also_refused=sum(1 for v in judged.values() if not v), injected=int(bool(injected)))
        return None, answer
    reason = answer.get("refused") or answer.get("reason") or "egress_not_allowed"
    if counting:
        return reason, answer
    log.event(9, "model", "EGRESS_REFUSED", run=run, job=JOB, provider=setup.job.get("provider"), model=setup.model,
              material=material, reason=reason)
    return reason, answer


def log_configured(setup: model_mod.Setup, cap: float | None) -> None:
    log.event(8, "harness", "HARNESS_CONFIGURED", package=pins.PACKAGE_VERSION, image=pins.IMAGE.split(":", 1)[-1][:16], job=JOB,
              model=setup.model, provider=(setup.recipient or {}).get("provider", "-"),
              provider_order=",".join(pins.PROVIDER["order"]) if (setup.recipient or {}).get("upstream_pin") else "-", spend_cap=cap if cap is not None else "-",
              design="passes", note_cap=f"{pins.NOTE_USD:.2f}", pass_seconds=pins.PASS_SECONDS)


def log_refused(reason: str, *, infrastructure: bool = False) -> None:
    if infrastructure:
        log.event(10, "harness", "HARNESS_REFUSED", reason=reason, error_class="HarnessInfrastructure")
    else:
        log.event(9, "harness", "HARNESS_REFUSED", reason=reason)
