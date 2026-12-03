"""Digests of every module-level constant that shapes a model request (prompts, schemas, limits)."""

import importlib
import json
from hashlib import sha256

MODULES = ("memory_os.text_synthesis", "memory_os.text_editorial", "memory_os.text_source_review",
           "memory_os.text_fragments", "memory_os.section_models", "memory_os.section_evidence",
           "memory_os.section_map", "memory_os.direct_summary", "memory_os.description", "memory_os.facts",
           "memory_os.speech.brief", "memory_os.speech.guide")


def _plain(value):
    try:
        return json.dumps(value, sort_keys=True, default=lambda item: sorted(item, key=str)
                          if isinstance(item, (set, frozenset)) else None)
    except TypeError:
        return None


def pins():
    result = {}
    for name in MODULES:
        module = importlib.import_module(name)
        for key, value in sorted(vars(module).items()):
            if key == "GUIDE_VERSION" or key.startswith("__") or not (key.lstrip("_")[:1].isupper() and key.lstrip("_").upper() == key.lstrip("_")):
                continue
            text = _plain(value)
            if text is not None and isinstance(value, (str, dict, list, tuple, int)):
                result[f"{name}.{key}"] = sha256(text.encode()).hexdigest()
    from memory_os.speech.brief import SpeechBrief

    for size in (900, 11_000, 70_000):
        brief = SpeechBrief.for_transcript(size)
        for field in ("final_schema", "editorial_schema", "review_schema", "final_prompt", "review_prompt"):
            result[f"speech_brief[{size}].{field}"] = sha256(
                json.dumps(getattr(brief, field), sort_keys=True).encode()).hexdigest()
    return result
