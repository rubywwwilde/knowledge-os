"""By which method a file was read and described: numbers that a person raises, kept beside each result (SPEC-011).

Raising a number says that the results made under a lower one should be made again, and nothing else does. A change that is no reason to
read or describe the old files again leaves the number as it is. A result from before the numbers has none: older, unknown.
"""

# How a finished conversion was made. One number a kind, because each kind is read by code of its own and a recording takes hours: a
# better reading of PDF must not call a recording outdated.
READING = {"text": 1, "pdf": 1, "docx": 1, "pptx": 1, "xlsx": 1, "csv": 1, "html": 1, "epub": 1, "image": 1, "media": 1}

# How a finished description was made, for recordings and for every other kind: their prompts differ. Beside the number stands the digest
# of the prompts and class rules at the last decision about it (`harness_passes.rules_sha256`). A change of them changes the digest, and
# tests/test_method_marks.py then asks for the decision: raise the number and pin the new digest, or only pin the new digest.
DESCRIPTION = {
    "text": (1, "38d8c184ebd0d92ab7e969178d3d990b7eb60c29f429260bc07291a78e35c782"),
    "media": (1, "91722f24053122a43c75343444e921886420817d919add05fdfd878dbc524411"),
}


def described_as(kind: str) -> str:
    """The entry of `DESCRIPTION` for a file of this kind."""
    return "media" if kind == "media" else "text"


def of_reading(kind: str) -> int | None:
    """The number beside a conversion that is finished now."""
    return READING.get(kind)


def of_description(kind: str) -> tuple[int, str]:
    """The number beside a description that is finished now, and the digest of the prompts and class rules that made it. The digest tells
    one description from another; it is no reason to make one again."""
    from .harness_passes import rules_sha256

    name = described_as(kind)
    return DESCRIPTION[name][0], rules_sha256(name == "media")
