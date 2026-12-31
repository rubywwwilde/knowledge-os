"""Whether the page model may be asked for a picture now (SPEC-327, B2.2). Standard library only.

The worker installs a gate around one conversion. The page reader goes through `ask`: a closed gate records the picture as
`model_unreachable` with no request, and an outage is told to the gate before the next picture. Outside a conversion of the worker
nothing changes.
"""

from contextlib import contextmanager
from contextvars import ContextVar

# What a key that is not there, whose file is not safe to read, or that the provider does not accept leaves: nothing is read without a
# good one, and nothing is paid.
KEYS = frozenset({"key_missing", "key_file_unsafe", "model_key_refused"})
# What the person's spending limit leaves (`page_spend`): it has no room for one more picture, or it is no number, so none is sent.
SPENT = "harness_budget"
LIMIT = frozenset({SPENT, "harness_budget_config"})
# What an outage of the page model leaves: not reached, no answer in time, HTTP 429 or 500 and above, or no key to ask it with. The limit
# is one of them wherever a picture is counted or compared: nobody has looked at it, no text is given up for it, and it can be read later.
# A limit holds up only a model that costs money, and of such a one nothing but what its key left is read again without a person.
OUTAGE = frozenset({"model_unreachable", "model_timeout", "model_unavailable"}) | KEYS | LIMIT
# What a setting leaves: no page model was set up, or no rule let the material go to it. Nobody has looked at that picture.
SETTINGS = frozenset({"model_not_configured", "egress_not_allowed"})

_GATE = ContextVar("page_gate", default=None)


@contextmanager
def installed(gate):
    token = _GATE.set(gate)
    try:
        yield
    finally:
        _GATE.reset(token)


def ask(role, refusal, *args, **options):
    """`role.ask` behind the gate; `refusal` is the error class the reader raises."""
    gate = _GATE.get()
    if gate is None:
        return role.ask(*args, **options)
    if gate.closed():
        raise refusal("model_unreachable")
    try:
        return role.ask(*args, **options)
    except refusal as error:
        if error.args and error.args[0] in OUTAGE - LIMIT:
            gate.failed()
        raise
