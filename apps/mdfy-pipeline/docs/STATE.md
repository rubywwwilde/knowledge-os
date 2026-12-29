# Pipeline state

This checkout is based on `b7c31a4`. Work on recovery and rereading is present
locally. Check the working tree before treating any change as part of a build.
The [earlier module snapshot](archive/STATE.md) predates later host changes.

## Processing

- The [host integration](architecture/OPERATIONS.md#run-with-knowledge-os) hands
  file versions to the service. The host exposes processing and note reads to
  callers. A [repeat description](../scenarios/SPEC-114-enrich-again.md) can use
  the stored base without converting the original again.
- [Docling](specs/SPEC-090-docling-is-the-default-route-for-qualified-formats.md) is the default for eligible documents, tables and images
  when configured. Its [runtime and fallback rules](architecture/OPERATIONS.md#the-docling-default-route)
  depend on the Harness profile. Plain text and timed media retain dedicated readers.
- [Harness review passes](specs/SPEC-099-harness-enrich-with-review-passes-is-the-only-enrich.md) produce descriptions. The profile, models,
  spending limit and runtime must be configured separately. Without the profile,
  conversion can still produce a base note. [Format 2](specs/SPEC-097-the-harness-note-format-v2-a-lean-header-with-quote-ranges-and-no-contents.md) is opt-in.
- [Search](../../search/AGENTS.md) and [graph](../../graph/AGENTS.md) are separate
  consumers. Graph extraction and the use of graph results in answers have separate
  controls. See [the host configuration](../../../docs/install.md).

## Limits

A successful conversion can still have missed text or uncertain attribution.
A passing scenario applies to the tested version, input and model settings.
Search latency, speech criteria and cross-store erasure remain open in the
[module records](PLAN.md). Use the [current checks](ACCEPTANCE.md) when
evaluating changes after those records.
