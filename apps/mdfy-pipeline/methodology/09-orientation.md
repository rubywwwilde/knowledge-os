# Orientation in the code

Read the [map](templates/map.md) at `docs/architecture/MAP.md` before any
source file. It records which parts own which responsibilities. Link it
from `AGENTS.md`.

## The map

Keep the map on one screen. List code folders in the `roots` header as
comma-separated project-relative paths. Use `.` alone for the project
folder. Leave the field empty until the first code.

- **Parts** is one table with a row per part. Give its path as inline code
  in the first column, one line of responsibility, the reading entry point
  and dependencies.
- **Data** names stored data, locations, writers and readers.
- **Boundaries** lists each external system and the part that talks to it.
- **Flows** traces two or three paths from input through several parts to output.

Write “None” in any empty section.

Cover every direct child of each root in “Parts” except names starting
with `.` or `__`. A row covers the named file or folder, its descendants
and its containing folders. Build files outside the roots, such as lock
files, may have their own rows. Every path must exist.

Maintain the map by hand in the same task that changes a part, including
renames and removals. Describe only current responsibilities and locations.
Keep reasons in decisions and add `docs/architecture/<part>.md` for internal
details only when useful.

Generated indexes are optional navigation aids. If a project keeps one,
name its commands in `AGENTS.md`. Check claims against source and observations.

## What the check script checks

`gm.py check` requires the map, its reference in `AGENTS.md` and all four
sections. It checks that roots are project folders, each “Parts” row starts
with a column naming an existing project path in inline code and root
coverage follows the rules above. It issues a note for no roots or more
than 120 lines.
