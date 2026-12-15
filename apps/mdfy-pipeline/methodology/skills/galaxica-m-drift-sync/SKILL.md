---
name: galaxica-m-drift-sync
description: "Audit drift and reconcile project records in repositories that use galaxica-m. Use for a requested documentation sync, checkpoint reconciliation, drift audit, or architecture MAP.md refresh against source and evidence."
---

# Reconcile project records with galaxica-m

Use the target repository's `AGENTS.md` and local `methodology/README.md`. The project-relative chapters `methodology/01-principles.md`, `methodology/02-artifacts.md`, `methodology/03-workflows.md` and `methodology/09-orientation.md` define how to reconcile records, run a full drift audit and maintain the architecture map. When the repository has no local copy, use an established galaxica-m reference if the project or owner points to one. Treat a methodology-copy update as its own task.

## Establish the scope

Distinguish a findings-only review, a scoped sync such as updating the map, and a full Drift audit under the local workflow. Keep a findings-only review read-only. Review only the projects requested. For each, start with `docs/STATE.md`, `tasks/active/` and the architecture map. Record the current Git revision and working-tree status. For changed areas, find the applicable approved vision, roadmap, ready specs, decisions and recorded evidence. Identify whether a claim refers to working source, accepted behavior or a deployed environment.

Respect [explicit local index duties](#optional-indexes) throughout the assignment.

Run `python3 methodology/gm.py check .` from the project root when the local tool is available. Use its errors and notes to guide the review. A clean result establishes the checks the tool performs. Verify facts and behavior from their own sources.

For a full audit, follow the Drift audit procedure and role assignments in the local workflow. Check current claims through the assigned interfaces and authorized environments. Trace the result to logs and independently read state where applicable. If a required environment is unavailable, continue the source and document review, report what remains unverified, and keep the audit open. Use the project's rules for independent verification and task acceptance.

## Reconcile by file

| Record | Compare with | Update in a sync |
|---|---|---|
| `docs/STATE.md` | Current task status, accepted evidence and observed environment state | Rewrite current claims and next step. Set `updated` when edited and advance `audited` only after the full local audit is complete. |
| `docs/architecture/MAP.md` and affected part docs | Working source, ownership contracts, entry points, composition, storage and external interfaces | Correct changed paths, ownership, dependencies, data and flows. Use the map procedure below. |
| `AGENTS.md` and affected runbooks | Actual commands, configuration, interfaces and observed operations in scope | Correct factual instructions, paths and references. Use the project's decision process for changes to standing authority or policy. |
| Open `tasks/` | Work in the tree, governing criteria, dependencies and evidence | Update work logs and factual status. Apply moves, criterion acceptance and closure through the assigned roles. When source demonstrably diverges from accepted intent, create or update a defect task under the local workflow. |
| `OWNER.md` | Actual owner answers and outstanding decisions | Reconcile open requests and their recorded disposition according to the owner workflow. Preserve prior answers. |
| `docs/ROADMAP.md` and `docs/VISION.md` | Approved intent and supported progress | Reconcile status and references within local rules. Route changes to intent, priorities or scope through the owner. |
| Ready specs in `docs/specs/`, `docs/decisions/` and recorded scenarios | Approved requirements, decisions and acceptance criteria | Use the local review, amendment or supersession process to change the approved baseline. |
| Closed tasks and historical evidence | Original actions, results and verdicts | Preserve the record. Add a follow-up entry or task when a correction is needed. |
| `docs/LESSONS.md` | A new pitfall or technique observed in the work | Append a supported lesson when one emerged. |

## Refresh the architecture map

1. Read the existing `MAP.md` and the local Orientation chapter. Resolve the declared `roots` and compare their first-level entries with **Parts** under local coverage rules. Use the working-tree diff and relevant Git history to find additions, renames and deletions, then confirm against current source. Review the affected areas of **Data**, **Boundaries** and **Flows** even when the file list stayed the same.
2. Locate definitions, consumers and wiring in the current source. Symbol and module-docstring searches can help.
3. Where useful, a project inventory or the optional Python inventory below can show directory coverage, import directions and modules to inspect. Treat counts and module docstrings as leads. Read the entry point, composition, public port and owning code to establish responsibility and runtime wiring.
4. Edit only affected parts, data ownership, boundaries and flows whose facts changed. Write ownership in terms of what the part does, where reading starts and what it relies on. Use verified source paths. Keep the map concise and link to detailed part docs where needed.

### Optional indexes

The hand-maintained map is required. Use a current index only for navigation.
Check claims against source and observations. If an index is absent, stale or
unverified, use current source and text search.

Reconciliation alone gives no authority to create or update an index. Follow
explicit local duties within the assignment and existing grant, including
local safeguards and reporting. In a findings-only review leave all artifacts
untouched. Report any blocked duty and the reason, then continue independent
checks.

### Optional Python inventory

Run [`scripts/code_map.py`](scripts/code_map.py) from this skill's directory or pass its full path from the target project. Give it the explicit package directory, such as `src/my_package`, and use Python 3.10 or newer.

```sh
python3 methodology/skills/galaxica-m-drift-sync/scripts/code_map.py src/my_package --matrix
python3 methodology/skills/galaxica-m-drift-sync/scripts/code_map.py src/my_package --slice-group features --focus features/delivery
```

`--slice-group` can be repeated. The report goes to stdout and the run trace to stderr. `--md`, `--json` and `--mermaid` write only explicitly requested reports outside the package. This is a static inventory. It reads regular Python files without following symlinks or executing package code. Import edges include zero-use edges. Reference counts estimate lexical use and can be affected by rebinding and class scopes. Dynamic imports, injection, runtime dispatch, implicit initializers and re-export targets require inspection of the implementation.

## Verify the result

Rerun the local check after edits and inspect the diff against the initial working tree. Validate edited statements against their sources and preserve existing changes outside the scope. Report files changed or findings only, what source or evidence supports the result, and any remaining drift or decisions. Use `gm.py sync` only for an explicitly assigned update of the methodology copy. Runtime, deployment and Git operations follow the target project's existing authority.
