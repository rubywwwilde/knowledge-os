"""The model label each configured role reports, recorded once at worker start (SPEC-324, B1, "Model version").

A local role's label is the first model its own loopback endpoint lists at `<base_url>/models`; a cloud role's is the
configured model name; nothing else is recorded (no weights hash, no file read). An endpoint that does not answer, or
needs a key, leaves the role at `endpoint_unreported`; a role the check did not look at stays `not_checked`. The file
holds job names, labels and reason codes only, no address and no key. It is written beside the instance's database."""
from __future__ import annotations

import http.client
import json
import os
import re
import urllib.request
from pathlib import Path

FILE = "model-versions.json"
LABEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A loopback endpoint that answers with a redirect is not followed: it could lead off the machine."""

    def redirect_request(self, *_args, **_kwargs):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def _open(url, timeout):
    return _opener.open(url, timeout=timeout)


def _listed(base_url: str, opener=_open) -> str | None:
    try:
        with opener(base_url.rstrip("/") + "/models", timeout=3) as answer:
            body = json.loads(answer.read(1 << 16))
        label = (body.get("data") or [{}])[0].get("id")
    except (OSError, ValueError, AttributeError, IndexError, http.client.HTTPException):
        return None
    return label if isinstance(label, str) and LABEL.fullmatch(label) and "://" not in label else None


def collect(effective, opener=_open, environ=None) -> dict:
    result: dict = {}
    # A private offline run (MEMORY_OS_KWIZ_OFFLINE) makes no connection of any kind, not even to a loopback endpoint.
    offline = "MEMORY_OS_KWIZ_OFFLINE" in (os.environ if environ is None else environ)
    if effective is None:
        return result
    for name, job in effective.jobs.items():
        if job.state != "configured" or job.provider is None:
            continue
        provider = effective.providers.get(job.provider)
        if provider is None:
            result[name] = {"version": None, "reason": "not_checked"}
        elif provider.locality == "local":
            # Only an owner's models file names endpoints to ask: a built-in or variable-made configuration, and a private
            # offline run, make no connection at start.
            label = None if offline or getattr(effective, "origin", "file") != "file" else _listed(provider.base_url, opener) if provider.http and provider.loopback and provider.base_url else None
            skipped = offline or getattr(effective, "origin", "file") != "file"
            result[name] = {"version": label, "reason": "not_checked" if skipped else None if label else "endpoint_unreported"}
        elif job.model and LABEL.fullmatch(job.model) and "://" not in job.model:
            result[name] = {"version": job.model, "reason": None}
        else:
            result[name] = {"version": None, "reason": "not_checked"}
    return result


def record(effective, instance: Path, opener=_open) -> dict:
    labels = collect(effective, opener)
    target = instance / FILE
    temporary = target.with_name(FILE + ".tmp")
    temporary.write_text(json.dumps(labels, sort_keys=True))
    os.replace(temporary, target)
    return labels
