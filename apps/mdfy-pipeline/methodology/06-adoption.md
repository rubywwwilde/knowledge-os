# Adoption and updating

The `galaxica-m` repository owns the rules. Each project carries an exact,
versioned copy in `methodology/`, including `gm.py`. The tool needs only Python 3.

## Tool

| Command | Purpose | Run from |
|---|---|---|
| `python3 methodology/gm.py check .` | Check project records | Project |
| `python3 <galaxica-m>/methodology/gm.py init <folder>` | Create a project from the skeleton | Source repository |
| `python3 <galaxica-m>/methodology/gm.py sync <folder>` | Replace the project's copy | Source repository |
| `python3 methodology/gm.py snapshot <folder> <record file>` | Record files, links and folders, including ignored entries, excluding the top-level `.git` | Project |
| `python3 methodology/gm.py compare <before> <after> [<permitted path> ...]` | List changes and flag those outside permitted paths | Project |

`check` exits 1 on errors. Review notes at session start even when it exits 0.

For [delegated work](04-roles.md#handing-out-work), write each snapshot to a
new file outside the recorded folder. Give paths starting with `-` after `--`.
A completed comparison exits 0 if all changes are permitted and 1 otherwise.
A refusal exits 2. An unexpected exception also exits 1. Look for the completed
`Result:` line on stdout and check stderr for `UNEXPECTED_FAILURE`.

## Local MCP tools

Configure a stdio client to launch the server from the project with
Python 3.10 or newer. Substitute existing absolute directories without
symlinks. For example, give read access to a project and write access to
a separate folder for records and reports.

```sh
python3 -B methodology/gm_mcp.py --read /work/app --write /work/records
```

The launcher sets at least one grant. Repeat either flag as needed.
Each grant covers a whole tree, including read access for `--write`.
Isolate narrower assignments and restart when grants change. Trust the
launcher, installation, local runtime, Git configuration and files under
the account's control. Keep the filesystem stable during each call.

Use MCP 2025-11-25. After initialization, `tools/list` gives schemas and
defaults. Call `gm_check` with `{"path":"/work/app"}` or `gm_snapshot` with
`{"path":"/work/app","record":"/work/records/before"}`. Use absolute
paths except for `gm_compare`'s optional `permitted` list, relative to the
recorded tree. `gm_inventory` scans Python without executing it. Its
optional `md`, `json` and `mermaid` exports can replace files outside the
package. If the repository extends beyond the grants, inventory may omit
Git details. A snapshot can record Git state as unknown, which counts
as an outside change in a comparison.

Only from the source repository with its trusted `skeleton/`, launch
`python3 -B methodology/gm_mcp.py --source --write /work/app` to add
`gm_init` and `gm_sync`. Use an empty directory for creation or grant its
parent if authorised to write that entire tree. Sync discards local edits
as described under [Updating](#updating).

Stdout carries UTF-8 JSON-RPC only. Match `structuredContent.run` with
`run=` on stderr. For a separate native trace use
`GM_LOG=1 python3 methodology/gm.py check .`. Read the outcome and report.
Check errors and outside changes are completed findings even with exit 1.
For `isError`, read the cause and recovery instructions. After a partial
write or lost reply inspect the destinations before retrying.

## New project

1. Run `gm.py init <folder>` to install the skeleton and rules.
2. The Orchestrator drafts `docs/VISION.md` from the owner's words and
   requests approval in `OWNER.md`. Propose `docs/ROADMAP.md` with agent use
   through MCP from the first [product outcome](03-workflows.md#from-vision-to-tasks).
3. The Orchestrator records commands and stack in `AGENTS.md`. Add log and
   MCP connection instructions as code arrives. Fill in the
   [map](09-orientation.md) with the first code.
4. After owner approval of vision and roadmap, create tasks in `tasks/backlog/`.

## Existing project

1. Run `gm.py init` in an empty temporary folder. Transfer the skeleton and
   `methodology/`. Merge existing files by hand to avoid overwriting them.
2. [Organise existing documents](02-artifacts.md), keeping each fact once.
3. Rebuild `docs/STATE.md` and `docs/architecture/MAP.md` from checks against
   current code. Leave old notes out of both.
4. Resolve discrepancies until `gm.py check .` is clean.

## Updating

To compare the installed copy with the release, use
`python3 <galaxica-m>/methodology/gm.py check <folder>`. Only the source
can check the copy against the release. A newer or unreadable version or
a modified copy at the same version gives an error. **An older copy gets
only a note, even with local edits. Sync erases those edits.**

1. Run `gm.py sync <folder>` from the release. It stages the complete copy
   as `methodology.sync-new`, keeps the previous one as `methodology.sync-old`
   until installation succeeds, then removes the old one. No other project
   paths change.
2. Run `gm.py check .` in the project. Fix discrepancies in current documents
   including `AGENTS.md`, state, map, open tasks and draft specifications.
   Preserve the form of closed tasks, decisions and implemented specifications.
   Commit the update separately.

Sync refuses without changes if either temporary name exists in any form
or `methodology` is a symlink. A failed installation restores the old copy
where possible and reports leftovers. Inspect them before cleanup. If
`methodology/` is missing, restore it by renaming `methodology.sync-old`.
Remove only confirmed sync leftovers under the two temporary names before
retrying. Sync requires a real `methodology/` directory.

## MCP migration on adoption or update

Check backend and frontend workflows against [MCP requirements](10-verification.md#the-agent-interface).
Document checks and sync cannot establish compliance. Record gaps and
unverified coverage in `docs/STATE.md`, plan migration in tasks and
[amend open specifications](08-specification.md#changing-a-ready-specification).
Apply the rules before accepting changes to each affected workflow. Preserve
historical evidence.

## What is not done in a project

Never edit the copy or make local exceptions. Record an obstructive rule
as a lesson and a task in the source repository, then update the copy.

## Versions

Use `major.minor.patch`.

- **Patch** clarifies wording without changing meaning.
- **Minor** adds rules or checks. Existing projects may get new notes or errors.
- **Major** changes layout or document formats and requires rework.

Before 1.0.0 minor versions may include breaking changes.
