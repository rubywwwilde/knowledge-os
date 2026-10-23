---
name: glossary-check
description: Check that the terms in the glossary, docs/model.md, match the words the Knowledge OS code uses, after confirming the code is current, and propose numbered edits for the user to approve or reject. Use when someone asks whether the glossary is still accurate, before editing the glossary, or after an issue lands.
---

# Check the glossary's terms against the code

The glossary is `docs/model.md`. Until 2026-10-23 it was `docs/glossary.md`; that file was merged into `docs/model.md` when the relation-based model was approved.

The glossary exists so that "everyone who works on Knowledge OS, people and AI agents alike, uses every word for the same thing". Its rule is "one name per thing, one meaning per name". This skill checks exactly that: whether the words in the glossary and the words in the code name the same things, and whether each definition still describes what the code models.

It is not a feature review. Don't report behaviour the glossary doesn't describe, missing rules, or unfinished features. The one exception is a short appendix of glossary statements the code proves false (step 5).

Nothing changes until the user approves.

**Language.** Write the report in English by default, whatever language the user writes in. If the user asks for Russian, write the explanations in Russian. Quotes from the glossary and the code, and every `diff`, stay in English.

## 1. Make sure the code is current

Checking old code produces wrong findings, so do this first and put the result at the top of the report.

1. Run `git remote -v` and `git --no-optional-locks status --short --branch`. Use the source remote, usually `origin`, not `local`.
2. Run `git fetch <remote>`, then compare `HEAD` with `<remote>/main`: `git rev-list --left-right --count HEAD...<remote>/main`.
3. Act on the result:
   - **Up to date:** continue.
   - **Behind, clean worktree:** `git merge --ff-only <remote>/main`, then continue.
   - **Behind with local changes, or diverged:** stop and ask the user. Don't stash, reset or rebase.
   - **Fetch fails** (no access, offline, `[gone]` upstream): say so and give the commit you would check (`git log -1 --format='%h %ci %an %s'`). Ask whether to continue on it. If the user invokes the skill again after that question, take it as a yes.
4. Note uncommitted changes, and say whether any of them is code.

## 2. List the glossary's terms

Read `docs/model.md` whole, with line numbers, including the opening paragraphs that set its rules. For each term record:

- the term and its line;
- the definition sentence ("An X is a Y that Z");
- the identity criterion, where the entry gives one ("when two of them are the same thing");
- what it consists of or belongs to (a type has a parent; an option belongs to one property);
- *For now* marks and open questions.

Terms are the bold entry headings, plus multi-word expressions that rules use as if they were defined: for example "direct attachment", "effective field", "type tree", "section switcher". Also note words a rule relies on that no entry defines.

## 3. List the code's vocabulary, by audience

Collect the nouns that name domain things: not language or library words such as `Effect` or `SqlClient`. Record each with `file:line` and its audience:

- **User**: text the web app shows: headings, labels, buttons, placeholders, tooltips, `aria-label`s, empty states, error messages. Look in `apps/web/src/` at JSX text and string literals.
- **Agent**: what an MCP client or HTTP caller sees: operation and tool names, descriptions, input and result field names, error tags and messages. Look in `packages/domain/src/` (`Operations.ts`, `Property.ts`, `Type.ts`, `Errors.ts`, `Api.ts`) and `apps/server/src/Mcp.ts`.
- **Contributor**: names only people reading the code see: types, services, functions, tables, columns, migrations, comments. Look in `apps/server/src/` (`Lake.ts`, `Database.ts`, `Export.ts`) and the rest of `apps/web/src/`.
- **Model**: `packages/lake/src/` implements the model the glossary describes (`Schema.ts`, `Lake.ts`, `Read.ts`, `SystemObjects.ts`, `Name.ts`, `Errors.ts`), with its events in `docs/events.md`. Its words are contributor words for now, and become user and agent words once the app uses it.

Two implementations can exist at once: the running app (`packages/domain`, `apps/server`, `apps/web`) and `packages/lake`, which the app may not use yet. Check `git grep -l '@knowledge-os/lake' apps` to see which one the app runs on, and say so in the report. Where the running app still uses the old model's words because it hasn't moved to `packages/lake`, that is pending migration, not a glossary finding: list those words on one line under "Not migrated yet" and propose no edits for them. Compare the glossary's model terms with `packages/lake` first.

Start from what changed since the glossary was last edited (`git log -1 --format=%h -- docs/model.md`, then `git diff --stat <that>..HEAD`), then cover the rest. Grep each glossary term in the code too, to see where it is used and in what sense.

## 4. Compare and classify

Each finding gets one kind:

- **T1. One thing, two names.** The glossary and the code, or two parts of the code, name the same thing differently. Example: the glossary's "effective field" against a result field named `effectiveProperties`.
- **T2. One name, two meanings.** The same word means different things in the glossary and the code, or in two places. Example: the glossary's "object" includes types, while the app's "No objects yet" means individual objects only.
- **T3. Missing term.** The user or an agent meets a domain word the glossary doesn't define. Contributor-only words count only when a contributor must understand them to work on the domain, and when they recur.
- **T4. Undefined or orphaned term.** A rule relies on a word no entry defines, or an entry names something the code has dropped or renamed. A term for a feature that isn't built yet is not orphaned: list it under "Not built yet".
- **T5. Definition drift.** The term is still used, but its definition, identity criterion, parts or owner no longer match how the code models it.
- **C. Decision in Linear.** If the Linear MCP server is available, read the **Fixed** sections of open issues in project KnowledgeOS. Report a decision that changes a term's meaning or identity, and name the issue. If Linear isn't available, say so and skip this kind.

Rank findings by audience: user and agent first, contributor last.

Evidence rules. Each one prevents a mistake made in an earlier run:

- Quote the glossary and give `file:line` for every code occurrence you rely on. Without both, it isn't a finding.
- Read words in context. A comment that uses "type" for a TypeScript type is not the domain term.
- Claim only what you checked. If you saw a word in three places, don't write "everywhere".
- Don't make a finding depend on an open product question. List such questions at the end.
- Mark anything inferred rather than read as *unverified*.

## 5. Appendix: false statements

While reading, note glossary statements about behaviour that the code proves false: the glossary says X, and the code does not-X. Only false statements. Don't list behaviour the glossary leaves out. Check library behaviour against the source of the version pinned in `pnpm-workspace.yaml`, not from memory.

## 6. Propose fixes

One numbered proposal per finding. A term mismatch can be fixed in the glossary, in the code, or in both, so say which you recommend and why:

- Fix the **glossary** when the code's word is better, or is already what users and agents see.
- Fix the **code** when the glossary's word is better. Renaming something users or agents see changes the product or the API: say so. Code changes are outside this skill, so list them as follow-ups for the user to schedule.

````markdown
### 1. [T1] "Effective field" in the glossary, `effectiveProperties` for agents

Audience: agent. Glossary (docs/glossary.md:76, from a check before the merge): "The effective field appears once per property ID..."
Code: `attach_property` says "effective field" (packages/domain/src/Operations.ts:134), while `get_schema` says "effective properties" and returns `effectiveProperties` (Operations.ts:166, 175).
Recommend: keep the glossary's word and name the result field in it. Code follow-up: say "effective fields" in the `get_schema` description; keep the field name, because renaming it changes the API.

```diff
- ...The effective field appears once per property ID, with every attachment source shown.
+ ...The effective field appears once per property ID, with every attachment source shown. `get_schema` returns effective fields as `effectiveProperties`.
```
````

Write glossary text in the glossary's own style: an entry starts "An X is a Y that Z"; rules are present tense and testable; *For now* marks a current product decision; *Open question* marks what isn't settled. Change only what the finding needs.

## 7. Report format

```markdown
## Glossary check, <short hash> (<date>)

Code: <up to date with origin/main | fast-forwarded from X to Y | could not verify: reason>.
Linear: <read N open issues | not available>.

Summary: N term findings (T1: n, T2: n, ...), M false statements.

## Terms
<numbered proposals, user and agent audience first>

## False statements
<numbered, continuing the numbering>

## Not migrated yet
<one line: old-model words the running app still uses until it moves to packages/lake>

## Not built yet
<one line: glossary terms for features that don't exist yet>

## Open questions noticed
<optional>

Reply with what to apply, for example: "approve 1, 2, 4; reject 3; 5 with this wording: ...".
```

## 8. Apply what the user approves

- Edit `docs/model.md` only for the approved numbers, with the approved wording.
- Show the resulting `git diff -- docs/model.md`. List rejected and deferred numbers, and approved code renames as follow-ups, so none is lost.
- If an approved edit makes `docs/mcp-schema.md`, `docs/development.md` or `docs/concept-of-use.md` use the old word, name the lines and propose them as new numbered items. Don't edit them unasked.
- Don't commit. AGENTS.md says to commit on `main` once the human approves the finished task. Offer a commit such as `Glossary: align terms with the code at <hash>`, listing the applied numbers and why.
