"""The Harness route of the graph module (SPEC-089): one extraction request answered by a DeepSeek Harness agent in a sealed container.

The thin runner of this package keeps the contract of the pipeline's Harness Enrich runtime (the pinned image, the container flags, the
broker as the only way out) and adds what the graph needs: three caps with their own reasons, the first refusal ending the attempt,
`temperature` 0, and the graph's own checks after the attempt (`draft.validate`, `quotes.find`). Nothing here sends a note's text to a
log, and no module of this package reads a key from anywhere but the call that hands it over.
"""
