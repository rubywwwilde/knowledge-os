"""Helpers for the language-of-the-readings tests (SPEC-015 AC-16, SPEC-016 AC-16, SPEC-019 AC-18)."""

from dataclasses import dataclass

from memory_os.model_roles import ModelRoles, Role


def recording_roles(visual_language=None):
    """Roles whose page reader records the `language` of every request and answers with a fixed reading.

    Returns (roles, calls). The reader is the page reader's shape (`read(ordinal, png, mode, *, language=None,
    use_transcription=True)`), so the shared `read_visual` and its trace run as they do on a real request.
    """
    calls: list = []

    @dataclass(frozen=True)
    class Roles(ModelRoles):
        def page_reader(self, digest, *, unit="page"):
            def read(ordinal, png, mode, *, language=None, use_transcription=True):
                calls.append(language)
                return {"text": f"Fictional reading {len(calls)}.", "claims": [], "credits": []}

            read.default_language = self.visual_language
            read.transcription_digest = lambda ordinal, use_transcription=True: ""
            return read

    return Roles(page_role=Role("fixture", "http://127.0.0.1:9/v1", ""), visual_language=visual_language), calls


class HintSpy:
    """Counts the calls of `language_hint` that a converter module makes, and keeps the texts it was given."""

    def __init__(self, monkeypatch, module):
        self.texts: list[str] = []
        original = module.language_hint

        def spy(text):
            self.texts.append(text)
            return original(text)

        monkeypatch.setattr(module, "language_hint", spy)

    @property
    def calls(self):
        return len(self.texts)
