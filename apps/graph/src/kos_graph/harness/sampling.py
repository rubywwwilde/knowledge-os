"""The settable sampling of the graph's Harness route (SPEC-104 C7). Four settings, each with today's value as its default: temperature and
top_p in hundredths (integers, so no float is rounded on the control line, in the log or in the fingerprint), thinking (off, or on with a
budget of thinking tokens) and the output cap of one reply. A value given equal to its default is the default. The command reads them from its
options (`from_options`), the route holds them, the runner puts them on the broker's control line as `sampling`."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from kos_graph.errors import UsageError

DEFAULT_OUTPUT = 16384
MAX_OUTPUT = 32768
THINKING_MIN = 1024


@dataclass(frozen=True)
class Sampling:
    temperature: int = 0              # hundredths, 0 to 200
    top_p: int | None = None          # hundredths, 1 to 100; None: the key is not sent
    thinking_budget: int | None = None   # thinking tokens, 1,024 to the cap less 1; None: thinking off
    max_output: int = DEFAULT_OUTPUT  # tokens of one reply, 1 to 32,768

    @property
    def default(self) -> bool:
        return self == Sampling()

    def control(self) -> dict:
        """The broker's control line object (`sampling`)."""
        return {"temperature": self.temperature, "top_p": self.top_p, "thinking_budget": self.thinking_budget, "max_output": self.max_output}

    def digest_line(self) -> str:
        """The one line a non-default setting adds to `passes_digest` (SPEC-104 C7.6)."""
        return (f"sampling t={self.temperature} p={'-' if self.top_p is None else self.top_p} "
                f"think={'-' if self.thinking_budget is None else self.thinking_budget} out={self.max_output}")


def _hundredths(text, low, high, reason) -> int:
    try:
        value = Decimal(str(text).strip())
        scaled = value * 100 if value.is_finite() else None          # `1e999999999` overflows here (`decimal.Overflow`), an ArithmeticError like the others
        if scaled is None or scaled != scaled.to_integral_value() or not low <= scaled <= high:
            raise UsageError(reason)
        return int(scaled)
    except ArithmeticError:
        raise UsageError(reason) from None


def _integer(text, reason) -> int:
    try:
        return int(str(text).strip())
    except ValueError:
        raise UsageError(reason) from None


def from_options(temperature=None, top_p=None, thinking_budget=None, max_output=None) -> Sampling:
    """The sampling of `--harness-temperature`, `--harness-top-p` (decimals, read into hundredths), `--harness-thinking-budget` and
    `--harness-max-output`; an absent option is its default. Outside the bounds: `UsageError` (exit 2)."""
    cap = DEFAULT_OUTPUT if max_output is None else _integer(max_output, "harness_max_output_invalid")
    if not 1 <= cap <= MAX_OUTPUT:
        raise UsageError("harness_max_output_invalid")
    budget = None if thinking_budget is None else _integer(thinking_budget, "harness_thinking_budget_invalid")
    if budget is not None and not THINKING_MIN <= budget <= cap - 1:
        raise UsageError("harness_thinking_budget_invalid")
    return Sampling(0 if temperature is None else _hundredths(temperature, 0, 200, "harness_temperature_invalid"),
                    None if top_p is None else _hundredths(top_p, 1, 100, "harness_top_p_invalid"), budget, cap)


def given(args) -> bool:
    """Whether any of the four options was written on the command line."""
    return any(getattr(args, name, None) is not None for name in OPTIONS)


OPTIONS = ("harness_temperature", "harness_top_p", "harness_thinking_budget", "harness_max_output")


def of_args(args) -> Sampling:
    return from_options(args.harness_temperature, args.harness_top_p, args.harness_thinking_budget, args.harness_max_output)


def add_options(parser) -> None:
    parser.add_argument("--harness-temperature")      # SPEC-104 C7.2: decimals, 0 to 2
    parser.add_argument("--harness-top-p")            # above 0, at most 1
    parser.add_argument("--harness-thinking-budget")  # thinking on with this budget of tokens; absent: off
    parser.add_argument("--harness-max-output")       # tokens of one reply, 1 to 32,768
