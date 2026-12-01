---
id: DEC-067
title: The search child loads the pipeline's model_config.py from beside its own package, as it loads the readers, and the interim job and key variables are removed, not kept as a fallback
status: accepted
date: 2026-12-01
decided_by: architect
---

## Context

The owner decided on 2026-12-01 (translation): "Yes, right after the window": search takes its jobs from the models file as a slice of its own ([T-085](../../tasks/active/T-085-search-takes-its-models-from-the-models-file.md), [SPEC-067](../specs/SPEC-067-search-takes-its-models-from-the-models-file.md)). Until now the search child read its two jobs from `SEARCH_EMBED_JOB` and `SEARCH_RERANK_JOB` and its key from `SEARCH_KEY_FILE` and `SEARCH_KEY_NAME`, passed by the server from the host's environment ([SPEC-063](../specs/SPEC-063-agents-search-notes-by-words-and-meaning-over-mcp.md), "Jobs"). [SPEC-064](../specs/SPEC-064-one-models-file-per-instance-with-keys-by-reference-and-declared-egress.md) already gives search `embed_job(environ)`, `rerank_job(environ)` and `resolve_key(job, environ)` in `apps/mdfy-pipeline/src/memory_os/model_config.py`, a standard-library module that never raises, and [DEC-064](DEC-064-one-stdlib-parser-in-the-pipeline-reads-the-models-file-for-every-reader.md) makes it the one reader of the file. Wiring them in asks three questions the code will live with: how the child finds that module, what becomes of the interim variables, and which environment the child hands to the module.

Criteria: one source for what leaves the machine (SPEC-064's promise); no second parser or key reader; no change to either Python lock; an installed copy, which keeps the repository's layout (`docs/deployment.md`: the clone under the user's Applications folder, `uv sync --locked` in `apps/search`), works as a development checkout does; a fault is visible, never a silent fall to fewer engines; less code to keep.

## Options

**How the child finds `model_config.py`.**

1. **By a path relative to its own package** (`apps/search/src/kos_search/…` up to `apps/`, then `mdfy-pipeline/src/memory_os/model_config.py`), loaded with `importlib.util.spec_from_file_location`, exactly as `readers.py` already loads the pipeline's three note readers ([DEC-063](DEC-063-search-is-a-python-module-that-indexes-note-units-by-content.md)). Cost: it relies on the project being installed editable (uv's default for `uv sync`) inside the repository's layout; the readers already rely on that, and search has been accepted live on that basis (T-081). No new variable.
2. **By a variable the server sets** to an absolute path it computes from its own location. Cost: a new variable on the wire; the server learns a file layout of the pipeline that it otherwise never reads; a standalone `kos-search serve` (tests, a developer) must set it. It rests on the same layout, only on the server's side, so it buys nothing. Lost.
3. **The pipeline as a path dependency of the search project**, imported as `memory_os.model_config`. Cost: search's lock and environment take the pipeline package and its dependency tree; SPEC-063 AC-18 keeps `apps/search/uv.lock` unchanged, and the pipeline's environment must not gain torch while search's would gain the pipeline's converters. Lost.
4. **A copy of the module in search.** Two parsers that drift: what DEC-064 refused. Lost.

**What becomes of `SEARCH_EMBED_JOB`, `SEARCH_RERANK_JOB`, `SEARCH_KEY_FILE`, `SEARCH_KEY_NAME`.**

1. **Removed.** The server stops passing them, the child stops reading them, and the server names any of them still set in its own environment once at each spawn of the child (a name, never a value). Cost: an install that set them (only the stands, outside the repository, ever did: SPEC-063, "Whose data reaches a cloud job") loses its cloud jobs until its models file declares them; the log line says why. Gain: about 60 lines of the child (`read_key`, the override in `describe`, the variable reading), their tests (the key-file tests, the override tests, the second contract test), four variables in the server, the web tests' environment helper and four documents, all gone; one key reader (the module's) remains.
2. **Refused with a reason**: the child fails both jobs while any of them is set. Cost: the server must keep passing them for the child to see them, or refuse search's start itself; a stand whose file is right is broken by a leftover variable; the code that recognises them stays. Lost: a variable that can only describe a cloud egress is safer ignored than obeyed, and ignoring it is fail-safe (nothing leaves that the file does not allow).
3. **Kept as a fallback with no file.** Cost: two sources for what leaves, one of them judging no layer and no rule (the interim rule rested on "nobody sets them but the stand"); the child's own key reader kept beside the module's; every refusal criterion run in two forms. It contradicts SPEC-064's "one file says what leaves". Lost.

**The environment the child hands to the module.** Either its whole environment, or only `KOS_MODELS_CONFIG`, `SEARCH_EMBEDDING_MODEL` and `SEARCH_RERANKER_MODEL`. With a file, the module judges every variable of SPEC-064's phase 4 in the environment it is given; the server gives the child no `MEMORY_OS_*`, but a standalone run might inherit one and be refused for a variable search does not own. The three names alone. The server passes both override variables (today it passes only the first), so the child sees what SPEC-064 defines; a local reranker named by `SEARCH_RERANKER_MODEL` is then `failed` `job_not_run`, the documented state of a job not built, instead of being silently dropped.

## Decision

- The child loads `model_config.py` by its path relative to the child's own package, as the readers are loaded, registers it under a private module name while it runs (dataclasses look their module up), and calls only `embed_job`, `rerank_job` and `resolve_key`. When the file is missing, does not load, or lacks one of the three functions, both jobs are `failed` with the child's own reason `model_config_unloadable` from the start, with no probe and no call; words keep answering. No variable names the module.
- The four interim variables are removed from the server and the child. The server logs `SEARCH_VARIABLE_RETIRED` (importance 9, `variable`) for each still set when it spawns the child.
- The child gives the module a dictionary of `KOS_MODELS_CONFIG`, `SEARCH_EMBEDDING_MODEL` and `SEARCH_RERANKER_MODEL` taken from its own environment, each when set and not empty, and the same dictionary to every call. The server passes `KOS_MODELS_CONFIG` (the instance's `<DATA_DIR>/models.toml`, as it passes it to the pipeline) to `serve` alone, and both override variables when set.
- `model_config.py` and SPEC-064's answer shapes do not change. The key's source (`file`, `keychain`) is not in `embed_job`'s answer, so the child does not log it; the pipeline's start already logs it for search's jobs (`MODEL_JOB_CONFIGURED job=embed … key_source=…`), from the same file.

## Consequences

- One file says which model does each of search's jobs, with which key and what leaves; `config check` already shows search's rows and its egress rule beside the pipeline's, so the person has one picture.
- A cloud search job now needs the layer, rule and key-reference checks of SPEC-064: a stand that set the variables must move its jobs into its `models.toml`, and its pipeline variables too, since beside a file those are overrides or refused.
- The child depends at start on the pipeline's module file being present beside it. A broken or partial install shows `model_config_unloadable` on both jobs instead of loading a local model or calling a provider.
- A change of `models.toml` reaches search at the child's next start, as it reaches the pipeline at its next start; meanwhile `resolve_key`, called again when a job is `failed`, refuses a job the edited file no longer has (`model_not_configured`, `purpose=key`).
- Moving the module, or installing search other than editable inside the repository, breaks the readers and the jobs alike; both would move together, by a new decision.
