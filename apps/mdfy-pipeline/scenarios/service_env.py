"""The environment of every service or host process that a test or a scenario driver starts.

A started service must never receive the developer's own provider key or model settings by
accident: a test that passes `os.environ` through would send invented text to a real endpoint, or
fail only on one machine. `clean_environment` removes `OPENAI_API_KEY`, `OPENROUTER_API_KEY`, `OPENCODE_API_KEY`,
`KOS_MODELS_CONFIG` (the models file's path, SPEC-064) and every `MEMORY_OS_*` variable of the calling process and adds exactly what the caller names. A driver that needs the key
(a run against a real provider) names it: `clean_environment(OPENAI_API_KEY=key)`.
"""

import os
from collections.abc import Iterable, Mapping


STRIPPED = frozenset({"OPENAI_API_KEY", "OPENROUTER_API_KEY", "OPENCODE_API_KEY", "KOS_MODELS_CONFIG"})


def clean_environment(base: Mapping[str, str] | None = None, *, allow: Iterable[str] = (),
                      **named: str) -> dict[str, str]:
    """The calling process's environment (or `base`) without the key and the module's settings, plus `named`.

    `allow` names variables to pass through from that environment all the same, each by its exact name: a driver
    that means to run against a model says which variables it needs. A pattern is refused, so that no caller can
    copy the whole environment through the helper.
    """
    allowed = tuple(allow)
    if any(not name or any(mark in name for mark in "*?[") for name in allowed):
        raise ValueError("allow takes exact variable names")
    source = os.environ if base is None else base
    environment = {name: value for name, value in source.items()
                   if name not in STRIPPED and not name.startswith("MEMORY_OS_")}
    environment.update({name: source[name] for name in allowed if name in source})
    environment.update(named)
    return environment
