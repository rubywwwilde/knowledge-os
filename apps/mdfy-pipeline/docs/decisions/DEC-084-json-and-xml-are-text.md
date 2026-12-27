---
id: DEC-084
title: JSON and XML files are text, read whole and described by the Harness
status: accepted
date: 2026-12-12
decided_by: owner
amends: DEC-005
---

## Context

A chat export saved as JSON reached the app and was shown as a kind it does not read: the host gave `.json` no hint,
so the service stored it `skipped / unsupported_source`. Even with a hint, the text route refused it: the
recognition rule of SPEC-007, written under [DEC-005](DEC-005-watched-text-and-markdown.md), refused complete JSON
and XML that begins with a declaration, and [Q-033](../archive/OWNER.md#q-033--decision--closed--take-web-pages-calendars-and-telegram-exports-now)
put off web pages, calendars and Telegram exports. Since then the Harness passes route describes a file of any size whole from its
text, so a structured text file needs no reader of its own.

The owner, 2026-12-12 (translated): "What is the problem with giving it to the Harness as it is? JSON, and XML too,
are already structured formats; we can give them to the Harness in our pipeline without pre-processing. I think it
will cope."

## Options

Judged by: whether the owner's chat export becomes a described note, how much code each kind of file needs, and
what stays the same for the formats already read. Docling's input formats were checked in its documentation on
2026-12-12.

- Keep the refusal, and build a reader per export format (a chat export, a feed, a catalog). Exact structure, but a
  reader for every producer, which the owner's general-mechanism rule argues against.
- Send JSON and XML through Docling. Docling reads only a few named XML schemas and its own JSON, not arbitrary
  JSON or generic XML; it would add a step and nothing the text route lacks.
- Treat them as text: the host hints `.json` and `.xml` as `text`, and the text route stops refusing them. The note
  holds the source as it is (normalized like any text), and the Harness describes it with quotes checked against
  the source.

## Decision

The third. JSON and XML are text. An HTML or XHTML document is still refused on the text route; it is read only
under an `.html` or `.htm` name. At the first start after this change, a `.json` or `.xml` stored as `skipped` is
promoted to `text` by the host's existing start-up submission of hinted versions whose item is `unknown`, all such
files at once. The contract is
[SPEC-007, amendment of 2026-12-12](../specs/SPEC-007-watched-text-and-markdown.md).

It replaces these statements of DEC-005: its chosen route "for both suffixes" now holds for four, and its
reason against inferring text, that "structured text ... could become candidates for model dispatch", no longer
holds for JSON and XML, which are now such candidates on purpose.

## Consequences

- Any `.json` or `.xml` in a watched folder, configuration files included, now becomes a note and, under a Harness
  profile, is sent to the models file's Harness provider where an egress rule allows it (otherwise it ends
  `skipped / egress_not_allowed`) and costs a description (at most USD 0.50 each, within
  the day's ceiling that all descriptions share). Where that is not wanted, the file belongs outside the watched
  folders.
- A large export meets the text route's limits: a source over 50 MiB fails `source_limit`, a base note over 16 MiB
  fails `markdown_limit`.
- A JSON written with `\uXXXX` escapes holds no readable letters for a quote to match, so its description can lose
  quotes (`quote_not_found`); this is not measured yet.
- Q-033's deferral of Telegram exports is overtaken for exports saved as JSON: they are read as text, with no
  reader of their own. The roadmap line that still names the deferral is its writer's to update.
- Maintainability: one route fewer to keep than a reader per format; the cost moves to the Harness description,
  which is already bounded per file and per day.
