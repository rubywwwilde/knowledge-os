"""Step 1 of the Harness route (SPEC-089 "Configuration and the first profile"): the job `extract_graph_harness`, its key, and the egress
question for it. The direct job `extract_graph` stays required (it serves the second look) and is configured by `model.configure`."""

from __future__ import annotations

from kos_graph import log
from kos_graph.extraction import model as model_mod
from kos_graph.harness import pins

JOB = "extract_graph_harness"


def _base(environ: dict) -> dict:
    return {model_mod.CONFIG_VARIABLE: environ[model_mod.CONFIG_VARIABLE]} if environ.get(model_mod.CONFIG_VARIABLE) else {}


def route_ok(job: dict) -> bool:
    """The job names the pinned model on the OpenRouter base URL with exactly `request.provider = { order = [wafer, deepinfra], allow_fallbacks = false }`."""
    request = job.get("request") or {}
    return (job.get("model") == pins.MODEL and str(job.get("base_url") or "").rstrip("/") == pins.BASE_URL
            and request.get("provider") == pins.FILE_PROVIDER)


def configure(environ: dict, *, injected: bool, module=None) -> model_mod.Setup:
    """The job and, for a real run, its key; raises `ConfigRefused(reason)`: `model_not_configured` (or the file's own reason),
    `harness_route_refused`, `harness_profile_refused` (a layer other than `synthetic`), `key_missing` and the like."""
    module = module or model_mod.load_module()
    if module is None:
        raise model_mod.ConfigRefused("config_unreadable")
    base = _base(environ)
    job = module.extract_graph_job(dict(base), JOB)
    if "refused" in job:
        raise model_mod.ConfigRefused(job["refused"])
    if not route_ok(job):
        raise model_mod.ConfigRefused("harness_route_refused")
    direct = module.extract_graph_job(dict(base))             # required: the second look's job
    if "refused" in direct:
        raise model_mod.ConfigRefused(direct["refused"])
    if job.get("layer") not in ("synthetic", "owner"):
        raise model_mod.ConfigRefused("harness_profile_refused")
    if injected:
        return model_mod.Setup(job, None, job["model"], "-", job["layer"], job.get("base_url") or "", module, dict(base))
    given = dict(base)
    name = job.get("key_env")
    if name and environ.get(name):
        given[name] = environ[name]
    key = module.resolve_key(job, given)
    if isinstance(key, dict):
        raise model_mod.ConfigRefused(key.get("refused", "key_missing"))
    host = model_mod.https_host(job.get("base_url"))
    if host is None:
        raise model_mod.ConfigRefused("base_url_not_https")
    return model_mod.Setup(job, key, job["model"], host, job["layer"], job["base_url"], module, dict(base))


def same_jobs(harness: model_mod.Setup, direct: model_mod.Setup) -> bool:
    """Whether the two jobs name the same provider and model (one egress question then serves both)."""
    return harness.job.get("provider") == direct.job.get("provider") and harness.model == direct.model


def egress_check(setup: model_mod.Setup, content_id: str, also=(), run: str | None = None, injected: bool = False,
                 material: str = "text") -> tuple:
    """`(reason or None, answer)`: the question of `model.egress_check` for the Harness job (the same answer shapes, logged as job `extract_graph_harness`)."""
    try:
        pairs = {(d if isinstance(d, str) else d[0]): ("text" if isinstance(d, str) else d[1]) for d in also}
        answer = setup.module.extract_graph_allows(setup.job, content_id.split(":", 1)[-1], dict(setup.environ), material, pairs, JOB)
    except Exception:
        answer = {"refused": "config_unreadable"}
    if answer.get("allowed") is True:
        judged = answer.get("also") or {}
        log.event(7, "model", "EGRESS_DECIDED", run=run, job=JOB, provider=setup.job.get("provider"), model=setup.model,
                  material=material, scope=answer.get("scope"), also_allowed=sum(1 for v in judged.values() if v),
                  also_refused=sum(1 for v in judged.values() if not v), injected=int(bool(injected)))
        return None, answer
    reason = answer.get("refused") or answer.get("reason") or "egress_not_allowed"
    log.event(9, "model", "EGRESS_REFUSED", run=run, job=JOB, provider=setup.job.get("provider"), model=setup.model,
              material=material, reason=reason)
    return reason, answer


def log_configured(setup: model_mod.Setup, cap: float | None) -> None:
    log.event(8, "harness", "HARNESS_CONFIGURED", package=pins.PACKAGE_VERSION, image=pins.IMAGE.split(":", 1)[-1][:16], job=JOB,
              model=setup.model, provider_order=",".join(pins.PROVIDER["order"]), spend_cap=cap if cap is not None else "-",
              design="passes", note_cap=f"{pins.NOTE_USD:.2f}", pass_seconds=pins.PASS_SECONDS)


def log_refused(reason: str, *, infrastructure: bool = False) -> None:
    if infrastructure:
        log.event(10, "harness", "HARNESS_REFUSED", reason=reason, error_class="HarnessInfrastructure")
    else:
        log.event(9, "harness", "HARNESS_REFUSED", reason=reason)
