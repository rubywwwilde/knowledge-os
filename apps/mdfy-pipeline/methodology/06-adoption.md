# Adoption and updating

The methodology lives in one repository — `galaxica-m`. A project receives it as a verbatim copy in
the `methodology/` folder together with a version number. The copy exists so that the rules are at
hand for the agent; the source of truth is nevertheless single.

## Tool

`gm.py` lies in `methodology/` and arrives in the project together with the copy. Only Python 3 is
needed.

| Command | What it does | Where it is run from |
|---|---|---|
| `python3 methodology/gm.py check .` | Checks the project for conformance to the methodology | From the project |
| `python3 <galaxica-m>/methodology/gm.py init <folder>` | Creates a project from the skeleton | From the methodology repository |
| `python3 <galaxica-m>/methodology/gm.py sync <folder>` | Updates the methodology copy in the project | From the methodology repository |
| `python3 methodology/gm.py snapshot <folder> <record file>` | Records the state of a tree: every file, link and folder, those git ignores too | From the project |
| `python3 methodology/gm.py compare <before> <after> [<permitted path> ...]` | Lists what changed between two records and what lies outside the permitted paths | From the project |

`check` exits with code 1 if there are errors. Notes do not change the exit code, but they are worked
through when starting a session.

`snapshot` and `compare` serve the Orchestrator when it hands out work
([04-roles.md](04-roles.md), "Handing out work"). The record file lies outside the folder it
records and is never overwritten. `compare` exits with 0 when no change lies outside the
permitted paths, 1 when one does, and 2 when the two records cannot be compared.

## New project

1. `gm.py init <folder>` — the skeleton of documents and a copy of the methodology appear.
2. The owner tells the vision; the agent prepares `docs/VISION.md` and creates a request for
   approval in `OWNER.md`.
3. The Orchestrator fills in `AGENTS.md` (commands, stack; logs and the agent interface once
   there is code that runs) and proposes `docs/ROADMAP.md`. The map
   `docs/architecture/MAP.md` is filled in with the first code
   ([09-orientation.md](09-orientation.md)).
4. After approval — the first tasks in `tasks/backlog/`.

## Existing project

1. `gm.py init` into an empty temporary folder, then transferring the skeleton and `methodology/`
   into the project. Files that the project already has are not overwritten — they are merged with
   the skeleton by hand.
2. The existing documents are laid out in the places given in [02-artifacts.md](02-artifacts.md):
   every fact keeps one home, duplicates are removed.
3. `docs/STATE.md` and the map `docs/architecture/MAP.md` are written from scratch from the
   results of checking against the code, and are not carried over from old notes.
4. `gm.py check .` — until the result is clean.

## Updating

1. A new version is released in the methodology repository.
2. `gm.py sync <folder>` replaces `methodology/` in the project entirely. It writes the fresh
   copy as `methodology.sync-new`, keeps the old copy as `methodology.sync-old` until the fresh
   one is in place, then removes the old one; it creates, renames and removes nothing else in
   the project. A run that finds either of those two names, in any form, or a `methodology`
   that is a symbolic link, changes nothing and refuses; the refusal prints the step that puts
   the project back: if `methodology/` is missing, rename `methodology.sync-old` to
   `methodology`, remove what is left of `methodology.sync-new` and `methodology.sync-old`,
   and run `sync` again. A run that fails by itself puts the old copy back where it can and
   names what it left in the same way.
3. `gm.py check .` shows what in the project's documents has stopped conforming to the rules.
4. The discrepancies are fixed, and the update is committed as a separate commit. The
   documents that are still rewritten — `AGENTS.md`, `docs/STATE.md`, the map, open tasks,
   draft specifications — are brought to the new rules. Records keep their form: a closed
   task, a decision, a specification already built.

The copy is compared with the source only by `check` run from the methodology repository:
`python3 <galaxica-m>/methodology/gm.py check <folder>`. An outdated copy gives a note; a modified
copy of the same version, a copy with a number newer than the source, and a copy without a
readable number give an error. An edit in a copy with a number older than the source is not
distinguished from staleness by the check; `sync` erases it. A run from the project itself does
not see this: it has nothing to compare with.

## What is not done in a project

- `methodology/` is not edited.
- No local exceptions to the rules are made. If a rule gets in the way — a lesson and a task in
  the methodology repository, then an update.

## Versions

The number is `major.minor.patch`.

- **Patch** — a clarification of the text, the meaning of the rules does not change.
- **Minor** — a new rule or check; an existing project may get new notes and new errors.
- **Major** — the folder structure or the document format changes; the update requires rework.

Until version 1.0.0 the methodology is being broken in, and breaking changes are possible in minor
versions.
