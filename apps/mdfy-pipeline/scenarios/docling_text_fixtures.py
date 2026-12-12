"""Authored byte and structure oracles for the fictional SPEC-083 corpus."""

from dataclasses import dataclass
from itertools import cycle
import re


TARGET = "file:///tmp/t327-text-scenario/local-target.png"
UNKNOWN_ORIGIN = "https://text-comparison.invalid/"
UNDERSCORES = "_" * 14
DUPLICATE = "Дежурная группа сверила журнал 🧭."


@dataclass(frozen=True)
class Block:
    name: str
    text: str
    headings: tuple[str, ...] = ()
    protected: bool = False


@dataclass(frozen=True)
class Fixture:
    name: str
    filename: str
    mode: str
    raw: bytes
    source: bytes | None = None
    boundary_pairs: tuple[tuple[int, int], ...] = ()
    blocks: tuple[dict, ...] = ()
    codec: str = "utf-8"
    encoding: str = "utf-8"
    basis: str = "valid_utf8"
    bom_bytes: int = 0
    eligible_start_byte: int = 0
    local_only: bool = False
    frontmatter_unclosed: bool = False
    legacy: str = "auto"
    refusal: str | None = None
    kind: str = "text"


def text_fixture(name, filename, mode, blocks, *, codec="utf-8", bom=b"", encoding="utf-8",
                 basis="valid_utf8", legacy="auto", local_only=False, unclosed=False, final_lf=False):
    """Write canonical spans by construction, then independently encode each physical newline."""
    authored = []
    spans = []
    next_start = 0
    for block in blocks:
        encoded = block.text.encode("utf-8")
        end = next_start + len(encoded)
        spans.append({"name": block.name, "start_byte": next_start, "end_byte": end,
                      "headings": list(block.headings), "protected": block.protected})
        authored.append(block.text)
        next_start = end + 2
    canonical = "\n\n".join(authored) + ("\n" if final_lf else "")
    eols = cycle(("\r\n", "\n", "\r"))
    raw = bytearray(bom)
    position = 0
    mapping = [(0, len(bom))]
    for char in canonical:
        raw.extend((next(eols) if char == "\n" else char).encode(codec))
        position += len(char.encode("utf-8"))
        mapping.append((position, len(raw)))
    eligible = (spans[0]["end_byte"] + 1 if local_only and not unclosed
                else len(canonical.encode("utf-8")) if unclosed else 0)
    return Fixture(name, filename, mode, bytes(raw), canonical.encode("utf-8"), tuple(mapping), tuple(spans),
                   codec, encoding, basis, len(bom), eligible, local_only, unclosed, legacy)


def structured_blocks():
    first = ("Day entry",)
    second = ("Night entry",)
    day_shift = (*first, "Смена")
    night_shift = (*second, "Смена")
    return (
        Block("preamble", "Полевой журнал  \n\tПроверка до смены 🧪."),
        Block("heading-day", "# Day entry", first),
        Block("heading-day-shift", "## Смена", day_shift),
        Block("duplicate-a", DUPLICATE, day_shift),
        Block("list", "- First duty\n  - Second duty\n  - Третья задача 🌱\n- Final duty", day_shift, True),
        Block("table", "| Check | Owner |\n| --- | --- |\n| North | Жанна |\n| South | Арина |", day_shift, True),
        Block("code", f"```text\nrun = {UNDERSCORES}\n\trow stays  \n```", day_shift, True),
        Block("heading-night", "# Night entry", second),
        Block("heading-night-shift", "## Смена", night_shift),
        Block("duplicate-b", DUPLICATE, night_shift),
        Block("remote-image", f"![remote badge]({UNKNOWN_ORIGIN}badge.png)", night_shift),
        Block("local-image", f'<img alt="local badge" src="{TARGET}">', night_shift),
        Block("reference", f"[Read the handbook]({UNKNOWN_ORIGIN}guide)  ", night_shift),
    )


def marked_blocks(name):
    prefix = "---\nprivate_ref: synthetic-local-ticket"
    if name == "closed":
        prefix += "\n---"
    return (Block("source-yaml", prefix, protected=True),
            Block("heading", "# Local entry", ("Local entry",)),
            Block("body", "Только локальная проверка 🧪.", ("Local entry",)))


def corpus():
    return (
        text_fixture("literal-utf8", "night-shift", "literal", (
            Block("letter", "Dear Zara,\nThe Север gate is shut 🧭.\tLeave the latch open  "),
            Block("looks-markdown", "# This is a message subject\n- The leading dash is original."),
            Block("last", "Signed, Олег  "),
        )),
        text_fixture("literal-utf8-bom", "staging.txt", "literal", (
            Block("letter", "Локальная памятка 📝\nЧисло:\tсемь."),
            Block("last", "Копия остаётся в журнале.  "),
        ), bom=b"\xef\xbb\xbf", encoding="utf-8-bom", basis="byte_order_mark", final_lf=True),
        text_fixture("markdown-utf16-le", "inspection.md", "markdown", structured_blocks(),
                     codec="utf-16-le", bom=b"\xff\xfe", encoding="utf-16-le", basis="byte_order_mark"),
        text_fixture("markdown-utf16-be", "local-details.md", "markdown", marked_blocks("closed"),
                     codec="utf-16-be", bom=b"\xfe\xff", encoding="utf-16-be", basis="byte_order_mark",
                     local_only=True, final_lf=True),
        text_fixture("markdown-utf8-unclosed-yaml", "private-draft.md", "markdown", marked_blocks("unclosed"),
                     local_only=True, unclosed=True),
        text_fixture("literal-windows-1251", "reminder.Txt", "literal", (
            Block("letter", "Мария,\nпередай журнал дежурному.\tСпасибо."),
            Block("last", "До среды.  "),
        ), codec="cp1251", encoding="windows-1251", basis="setting", legacy="windows-1251"),
        text_fixture("markdown-windows-1252", "café.MD", "markdown", (
            Block("heading", "# Café inventory", ("Café inventory",)),
            Block("body", "Élodie has the café log — €8.\tIt is on the left.  ", ("Café inventory",)),
        ), codec="cp1252", encoding="windows-1252", basis="setting", legacy="windows-1252"),
        text_fixture("literal-auto-1251", "notice.txt", "literal", (
            Block("letter", "Мария, перенеси вечерний журнал дежурному."),
            Block("last", "Утром откроется западное отделение."),
        ), codec="cp1251", encoding="windows-1251", basis="letters"),
        text_fixture("markdown-auto-1252", "opening.md", "markdown", (
            Block("heading", "# Café hours", ("Café hours",)),
            Block("body", "Élodie vient de vérifier les relevés du café. "
                  "Ces horaires resteront affichés jusqu’à samedi.", ("Café hours",)),
        ), codec="cp1252", encoding="windows-1252", basis="letters"),
        Fixture("refuse-utf32", "source.txt", "literal", b"\xff\xfe\x00\x00A\x00\x00\x00",
                refusal="invalid_text_encoding"),
        Fixture("refuse-malformed-bom", "source.md", "markdown", b"\xfe\xff\xd8\x00",
                refusal="invalid_text_encoding"),
        Fixture("refuse-legacy-off", "source.txt", "literal", b"caf\xe9\n", legacy="none",
                refusal="invalid_text_encoding"),
        Fixture("refuse-whitespace", "source.txt", "literal", b" \t\r\n\r ", refusal="empty_source"),
        Fixture("refuse-html-document", "source.md", "markdown", b"<!doctype html><p>synthetic</p>\n",
                refusal="unsupported_format"),
        Fixture("refuse-controls", "source.txt", "literal", b"Synthetic\x00bytes\n",
                refusal="unsupported_format"),
        Fixture("refuse-embedded-escape", "source.md", "markdown", b"Synthetic\x1bbytes\n",
                refusal="unsupported_format"),
    )


def frozen_raw_interval(fixture, start, end):
    boundaries = dict(fixture.boundary_pairs)
    return boundaries[start], boundaries[end]


def normalized(raw, codec):
    return re.sub(r"\r\n?", "\n", raw.decode(codec)).encode("utf-8")
