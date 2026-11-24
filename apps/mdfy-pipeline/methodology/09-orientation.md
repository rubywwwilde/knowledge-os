# Orientation in the code

An agent that enters a project asks which part of the code answers for what. The code does not
say: it is a statement of intent. The answer is the **map**, `docs/architecture/MAP.md`, kept
in the repository and read before any source file. The template is
[templates/map.md](templates/map.md); `AGENTS.md` refers to the map.

## The map

It fits on one screen — above 120 lines the check issues a note.

Header: `roots` — the folders that hold the project's code, separated by commas, as paths from
the project folder. A single dot, and nothing else, means the project folder itself. The field
stays empty while the project has no code; the check then issues a note.

Sections:

- **Parts** — one table, one row for each part: its path as inline code, what it is responsible
  for in one line, where reading it starts, which other parts it depends on.
- **Data** — what the system stores and where; which part writes it and which parts read it.
- **Boundaries** — everything outside the code that it talks to, and the part that owns each
  conversation.
- **Flows** — two or three paths through several parts: what comes in, which parts it passes,
  what comes out.

A section with nothing to say holds the word "None".

Rules:

- Every folder and file directly inside a root is named in "Parts" — itself, a path inside it,
  or a folder that contains it. Names that begin with a dot or with two underscores do not
  count. This is what makes a new part visible: the check fails until the map names it.
- Every path in "Parts" exists. A part that was removed or renamed leaves the map in the same
  change.
- Files the build needs that lie under no root — the list of packages, the lock file — may
  have rows of their own.
- The map says what and where, as the code is now: no history, no plans. Why a part is built
  this way is in the decisions. How a part works inside goes into a file of its own,
  `docs/architecture/<part>.md`, written only when the part needs it.
- The map is changed in the same task that changes what it describes.

A project may also keep an index that a tool builds from the code — a graph of calls, a symbol
table. `AGENTS.md` then names its commands. An index points to the code; it is not evidence of
what the code does.

## What the check script checks

`gm.py check` verifies that `AGENTS.md` refers to `docs/architecture/MAP.md`; that the map
exists and has the four sections; that every root named in the header is a folder inside the
project; that every row of "Parts" names a path as inline code in its first column and the
path exists; and that every folder and file directly inside a root is named in "Parts". It
issues a note when the map names no root and when the map is longer than 120 lines.
