---
id: T-028
title: Say in the trace whether speech recognition uses the accelerator
status: backlog
roadmap: R-03
created: 2026-11-23
updated: 2026-11-23
---

## Goal

An operator who reads the log of a speech conversion can tell whether recognition ran on the accelerator or on the processor alone. Today the choice decides whether a recording near the 120-minute maximum converts inside the 20-minute conversion limit, and no trace event names it.

## Acceptance criteria

- [ ] The speech specification names the field and the event that carries it (an Architect amends it before any code; `SPEECH_MODEL_VERIFIED` or `SPEECH_RECOGNITION_COMPLETED` are the candidates named in [T-014](../done/T-014-recognize-speech-that-runs-past-a-window.md)).
- [ ] With `MEMORY_OS_WHISPER_GPU=1` and without it, a conversion through the running host logs the field with the value actually used, in the module's log and in the host's relayed trace; the host's trace allowlist admits it and the shared sample of trace lines carries it.
- [ ] A conversion that stops on `media_timeout` can be told apart, from the log alone, as a processor-only or an accelerator run.

## Evidence

Measured by the drift audit of 2026-11-23, by reading the code at the code before this change plus the working tree: `speech/runtime.py` reads `MEMORY_OS_WHISPER_GPU` (line 339) and passes it into the recognizer child and into the recipe hash (line 351); no `trace(...)` call in `src/memory_os/speech/` carries it. [T-014](../done/T-014-recognize-speech-that-runs-past-a-window.md) records three processor-only runs that were taken for an effect of machine load because nothing in the log said the accelerator was off. The owner's choice about long recordings ([Q-016](../../docs/archive/OWNER.md)) does not change the need for this field.

## Work log

- 2026-11-23 · Orchestrator (drift audit). Created from the audit: the trace omits a branch that decides the outcome of a long conversion (the [logging rules](../../docs/architecture/LOGGING.md)). Not started.
