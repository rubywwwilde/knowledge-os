"""What a call to the page model costs, held against the spending limit the person set for descriptions (`MEMORY_OS_DSH_PILOT_CAP_USD`).

There is one limit and one count, the one of `harness_worker`: a UTC day under the `owner` profile, kept on the disk so that a restart does
not give the limit again, and one start of the process otherwise, in memory. A call books its reservation there before it is sent, so that
calls at the same time cannot pass the limit together, and is settled at what the provider says it cost, or at its tokens times the job's
listed prices. A call whose cost nobody names, and one without an answer, stay booked at the reservation and are counted as `uncertain`.
Without a limit nothing is held, and the figure is said all the same.

The descriptions share the limit. When a file that has one of a paid model is started again, what a new one needs at the least is kept free
from before its first picture until the new one starts (`hold`), so that the pictures of the files behind it cannot use it up.

A page model declared `local` costs nothing: the caller passes `free`, or does not ask. Nothing of an answer but its `usage` is looked at.
"""

from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
import os

from . import harness_worker
from .harness_broker import _at, _count, _number
from .page_gate import SPENT

# What a call is booked at when the models file lists no price: about a page of dense text read by a middling cloud model. The first call
# that is known to cost more raises it for as long as the count of the limit goes on: the UTC day under `owner`, or the process.
CALL_USD = .02
CALL_TOKENS = (10_000, 8_000)      # with listed prices: one large picture and its prompt in, a long page of text and claims out
SETTLED = ["cost"]                 # `usage.cost`, unless the provider's entry names another field

_open = ContextVar("page_spend_call", default=None)
_file = ContextVar("page_spend_file", default=None)


def _limited():
    return harness_worker.PILOT_CAP_ENV in os.environ


def _at_prices(prices, tokens):
    """USD of `(input, output)` tokens at the highest listed prices; `prices` are the rows of the job's `listed_prices`."""
    return sum(count * max(row[column] for row in prices) for column, count in enumerate(tokens, 1)) / 1_000_000


def _estimate(prices):
    return max(_at_prices(prices, CALL_TOKENS) if prices else CALL_USD, harness_worker.PILOT_DEAREST)


def _left():
    """What the limit still has, and why nothing may be spent when it is no number. First of all: it starts the count anew on a new day."""
    try:
        return harness_worker.ceiling_left(), None
    except RuntimeError as error:
        return 0., error.args[0]


def _reservation(prices, left):
    """What a call is booked at. While nothing is spent one call goes whatever is left: an estimate above the whole limit would refuse
    every picture for ever."""
    estimate = _estimate(prices)
    return min(estimate, left) if left > 0 and round(harness_worker.PILOT_CHARGED, 6) <= 0 else estimate


def refusal(prices, beside=0.):
    """Why no picture may be sent to a page model that is paid for, or None: the limit has no room for one more call beside this many USD, or
    is no number."""
    if not _limited():
        return None
    left, invalid = _left()
    left = round(left - beside, 6)
    return invalid or (None if left >= _reservation(prices, left) else SPENT)


def description():
    """The least that a description by a paid model needs, and why the limit has no room for it, or None."""
    from .harness_passes import MIN_CEILING

    left, invalid = _left() if _limited() else (MIN_CEILING, None)
    return MIN_CEILING, invalid or (None if left >= MIN_CEILING else SPENT)


def hold(item_id):
    """Keep that much free for the description of this file, if there is room. It is no charge: `release` gives it back whole."""
    release(item_id)
    least, refused = description()
    if refused is None and _limited():
        with harness_worker.PILOT_LOCK:
            harness_worker.PILOT_HELD[item_id] = least


def release(item_id):
    """Whether something was held for the file."""
    with harness_worker.PILOT_LOCK:
        return harness_worker.PILOT_HELD.pop(item_id, None) is not None


def keep_holds(due):
    """Give back what is held for a file whose description is not due any more, by `due(item_id)`, however its conversion ended."""
    for item_id in list(harness_worker.PILOT_HELD):
        if not due(item_id):
            release(item_id)


def saw(receipt):
    """`Role.ask` hands over what its transport reported of the open call. The `usage` in it is for this module alone and is taken out."""
    call = _open.get()
    if isinstance(receipt, dict):
        usage = receipt.pop("usage", None)
        if call is not None:
            call.update({key: receipt.get(key) for key in ("dispatched", "http_status", "transport_error")}, usage=usage)


def _cost(receipt, provider, prices):
    """USD of one call by its receipt, or None when nobody says."""
    if receipt.get("dispatched") is False or receipt.get("transport_error") in ("dns", "refused"):
        return 0.                  # it did not leave this computer
    if receipt.get("http_status") not in (None, 200):
        return 0.                  # the provider did not take it
    usage = receipt.get("usage")
    out = _count(_at(usage, ["completion_tokens"]))
    settled, drawn = (path.split(".")[1:] if path else None for path in
                      (getattr(provider, "settled_cost", None), getattr(provider, "drawn_allowance", None)))
    for path in (settled or SETTLED, drawn):
        figure = _number(_at(usage, path)) if path else None
        # In a field of the provider's own a zero beside output tokens is no price (SPEC-064's zero rule).
        if figure is not None and (figure > 0 or path == SETTLED or not out):
            return figure
    tokens = _count(_at(usage, ["prompt_tokens"])), out
    return _at_prices(prices, tokens) if prices and None not in tokens else None


@contextmanager
def call(refused, provider, prices, free):
    """One request to the page model: booked before it is sent, settled when it has ended. `refused` is the error class of the reader."""
    limited = not free and _limited()
    left = _left()[0] if limited else 0.
    amount, receipt = 0. if free else _estimate(prices), {}
    with ExitStack() as stack:
        budget = None
        if limited:
            try:
                budget = stack.enter_context(harness_worker._reserve(_reservation(prices, left)))
            except RuntimeError as error:
                raise refused(error.args[0]) from None
            budget.requests[1] = amount
        try:
            with _open.set(receipt):
                yield
        finally:
            cost = 0. if free else _cost(receipt, provider, prices)
            if cost is not None:
                with harness_worker.PILOT_LOCK:
                    harness_worker.PILOT_DEAREST = max(cost, harness_worker.PILOT_DEAREST)
                if budget is not None:
                    budget.outcomes[1] = cost
            tally = _file.get()
            if tally is not None and receipt.get("dispatched") is not False:
                tally["count"] += 1
                tally["cost_usd"] += amount if cost is None else cost
                tally["uncertain"] += cost is None


@contextmanager
def counting(trace):
    """Around the conversion of one file: when it has ended, one line says how many calls it made and what they cost."""
    tally = {"count": 0, "cost_usd": 0., "uncertain": 0}
    try:
        with _file.set(tally):
            yield
    finally:
        if tally["count"]:
            trace(9, "PICTURE_CALLS_COUNTED", **{**tally, "cost_usd": f"{tally['cost_usd']:.6f}"})
