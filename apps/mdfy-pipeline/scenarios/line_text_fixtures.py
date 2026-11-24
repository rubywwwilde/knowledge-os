"""Fictional long texts without blank lines, for the line-cut acceptance of SPEC-018.

    uv run --locked python -B scenarios/line_text_fixtures.py SEED OUT_DIR

Writes one UTF-8 file per shape into the new directory OUT_DIR and prints `name sha256` for each. The
same seed gives the same bytes. Message and log texts use only letters, digits, spaces and `. , ! ? - '`,
so every line boundary of the chat, the log and the table is neutral.
"""

import hashlib
import pathlib
import random
import sys

NAMES = ("Mira", "Oren", "Tava", "Idris", "Nell", "Joss", "Pia", "Kade", "Runa", "Teo", "Lio", "Sabe")
WORDS = (
    "harbour", "lantern", "meeting", "tomorrow", "calibrate", "gauge", "ferry", "schedule", "weather", "ready",
    "report", "window", "morning", "paper", "sample", "river", "bridge", "garden", "signal", "update", "north",
    "south", "quiet", "copper", "market", "engine", "ticket", "season", "winter", "summer", "canvas", "orchard",
    "well-known", "plan", "check", "again", "thanks", "sorry", "maybe", "later", "bring", "water", "stone",
    "light", "table", "chair", "notes", "review", "draft", "final", "yes", "no", "okay", "great", "tide",
)
MARKS = (".", ",", "!", "?", "")
TARGET = 60_000
LONG = 70_000


def text(rng: random.Random, size: int) -> str:
    """Words and marks of exactly `size` characters that neither start nor end with a space."""
    parts = []
    length = 0
    while length < size:
        word = rng.choice(WORDS) + rng.choice(MARKS)
        parts.append(word)
        length += len(word) + 1
    value = " ".join(parts)[:size]
    if value.endswith((" ", "-")):
        value = value[:-1] + "x"
    return value


def chat_line(rng: random.Random, minute: int, size: int) -> str:
    """`[YYYY-MM-DD HH:MM] Name: text` of exactly `size` characters (at least 30)."""
    stamp = f"[2026-{1 + minute // 43200 % 12:02d}-{1 + minute // 1440 % 28:02d} {minute // 60 % 24:02d}:{minute % 60:02d}]"
    head = f"{stamp} {rng.choice(NAMES)}: "
    return head + text(rng, max(1, size - len(head)))


def lines_of(rng: random.Random, make, total: int, mean: int) -> list[str]:
    """Lines from `make(rng, number, size)` whose total with their LFs is exactly `total` characters."""
    lines = []
    used = 0
    while total - used > 2 * mean:
        line = make(rng, len(lines), rng.randint(mean // 2, mean * 3 // 2))
        lines.append(line)
        used += len(line) + 1
    lines.append(make(rng, len(lines), total - used - 1))
    return lines


def chat(rng: random.Random, total: int | None = None) -> str:
    make = lambda r, number, size: chat_line(r, 600 + number * 3, size)  # noqa: E731
    if total is not None:
        return "\n".join(lines_of(rng, make, total, 75)) + "\n"
    # 3,900 to 4,100 lines of 300,100 to 305,000 characters in all, with their LFs
    count, total = rng.randint(3_900, 4_100), rng.randint(300_100, 305_000)
    sizes = [rng.randint(40, 110) for _ in range(count)]
    difference = total - count - sum(sizes)
    while difference:
        number = rng.randrange(count)
        step = 1 if difference > 0 else -1
        if 34 <= sizes[number] + step <= 250:
            sizes[number] += step
            difference -= step
    return "\n".join(make(rng, number, size) for number, size in enumerate(sizes)) + "\n"


def log(rng: random.Random) -> str:
    def make(r, number, size):
        head = (f"2026-01-05T{10 + number // 3600 % 12:02d}:{number // 60 % 60:02d}:{number % 60:02d}Z "
                f"{r.choice(('INFO', 'WARN', 'DEBUG'))} worker-{r.randint(1, 9)} ")
        return head + text(r, max(1, size - len(head)))
    return "\n".join(lines_of(rng, make, 120_400, 70)) + "\n"


def table(rng: random.Random) -> str:
    def make(r, number, size):
        first = size // 3
        return f"| {text(r, first)} | {text(r, first)} | {text(r, max(1, size - 2 * first - 10))} |"
    return "\n".join(lines_of(rng, make, 120_400, 66)) + "\n"


def short(rng: random.Random) -> str:
    return text(rng, 80) + ".\n"


def edge(rng: random.Random) -> str:
    """A 60,000-character paragraph of chat lines (final LF included), one blank line, a short paragraph."""
    make = lambda r, number, size: chat_line(r, 900 + number * 3, max(size, 34))  # noqa: E731
    return "\n".join(lines_of(rng, make, TARGET, 75)) + "\n\n" + short(rng)


def boundary(rng: random.Random) -> str:
    """The next block starts exactly 60,000 characters after the paragraph's start."""
    make = lambda r, number, size: chat_line(r, 900 + number * 3, max(size, 34))  # noqa: E731
    return "\n".join(lines_of(rng, make, TARGET - 1, 75)) + "\n\n" + short(rng)


def mixed(rng: random.Random) -> str:
    """A long paragraph of chat lines holding lines that are not neutral cuts, at fixed line numbers."""
    lines = chat(rng).splitlines()
    marks = {
        # a code span over three lines (the breaks after its first and second line are inside it)
        400: lambda: chat_line(rng, 5, 60)[:40] + " `code starts here",
        401: lambda: chat_line(rng, 6, 60) + " code goes on",
        402: lambda: chat_line(rng, 7, 60) + " code ends` and after",
        # an emphasis over two lines
        900: lambda: chat_line(rng, 8, 60)[:40] + " *emphasis begins here",
        901: lambda: chat_line(rng, 9, 60) + " emphasis ends* and after",
        # lines that would open another block after an inserted blank line
        1400: lambda: "    " + chat_line(rng, 10, 60),
        1800: lambda: "[label]: /target",
        2200: lambda: "2. item",
    }
    for number, make in marks.items():
        lines[number] = make()
    return "\n".join(lines) + "\n"


def long_line(rng: random.Random) -> str:
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
    blob = "".join(rng.choice(alphabet) for _ in range(LONG))
    return short(rng) + "\n" + blob + "\n\n" + short(rng)


def uncuttable(rng: random.Random) -> str:
    """A 70,000-character paragraph of many lines inside one code span."""
    lines = lines_of(rng, lambda r, number, size: text(r, max(size, 30)), LONG, 80)
    lines[0] = "`" + lines[0]
    lines[-1] += "`"
    return "\n".join(lines) + "\n"


def protected(rng: random.Random) -> dict[str, str]:
    def body(kind: str) -> str:
        def one(prefix, wrap=lambda line: line):
            return lines_of(rng, lambda r, number, size: wrap(prefix + text(r, max(size, 30))), LONG, 80)
        if kind == "fence":
            return "```\n" + "\n".join(one("")) + "\n```\n"
        if kind == "list":
            return "\n".join(one("- ")) + "\n"
        if kind == "quote":
            return "\n".join(one("> ")) + "\n"
        if kind == "table":
            rows = one("", lambda line: f"| {line[:20]} | {line[20:]} |")
            return "| a | b |\n|---|---|\n" + "\n".join(rows) + "\n"
        return "<div>\n" + "\n".join(one("")) + "\n</div>\n"
    return {f"protected-{kind}": body(kind) for kind in ("fence", "list", "quote", "table", "html")}


def generate(seed: int) -> dict[str, str]:
    def at(name):
        return random.Random(f"{seed}:{name}")
    files = {
        "chat": chat(at("chat")), "log": log(at("log")), "table": table(at("table")),
        "edge": edge(at("edge")), "boundary": boundary(at("boundary")), "mixed": mixed(at("mixed")),
        "long-line": long_line(at("long-line")), "uncuttable": uncuttable(at("uncuttable")),
    }
    files.update(protected(at("protected")))
    return files


def main(argv: list[str]) -> int:
    if len(argv) != 3 or not argv[1].lstrip("-").isdigit():
        print(__doc__, file=sys.stderr)
        return 2
    out = pathlib.Path(argv[2])
    out.mkdir(parents=True)
    for name, value in generate(int(argv[1])).items():
        raw = value.encode()
        (out / f"{name}.txt").write_bytes(raw)
        print(name, hashlib.sha256(raw).hexdigest(), len(value))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
