"""Native text and PDF requests are byte-identical to the checkpoint before guide version 2, except where SPEC-020
adds the facts: the discovery prompt and schema, the intermediate, final and editorial prompts and the three
synthesis schemas (the digests below are the checkpoint's with those changes; review and the synthesis catalog
prompt are unchanged). SPEC-071 (Revision 2) adds one request per description, the type request, and changes none
of these: the final and editorial prompts and schemas are those of `fbc04d2`.

The expected values are pinned digests, taken once from the code before this change: the
SHA-256 of each prompt string and of each schema as canonical JSON (sorted keys, compact), and
of the system prompt and schema of every request one native text description sends.
"""

import hashlib
import json

from memory_os.description import TYPE_SCHEMA
from memory_os import text_editorial, text_fragments, text_source_review, text_synthesis
from memory_os.model_roles import Role
from memory_os.text_fragments import FRAGMENT_SCHEMA
from test_text_route import TEXT_ROLE, decoded_rows, describe, discovered, source_item, synthesized


def digest(value):
    raw = value if isinstance(value, str) else json.dumps(value, sort_keys=True, separators=(",", ":"),
                                                          ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


PINNED = {
    "synthesis.PROMPT": "6bc443d2bf020651e81f731954290809b4ece6caac29727bdcdace53c5cc575c",
    "synthesis.INTERMEDIATE_PROMPT": "42ad40d53deabe85be819823b3a27850a90493b83a0dd7ec9b3458390ce6ea27",
    "synthesis.FINAL_PROMPT": "59dd39a65ddfb0e5c0d78135f8db4defeaa46c9fbac85bf246b973948f588dde",
    "editorial.PROMPT": "3f3da18b62161dc9c11dead7108344c2ba8fa75519b025c2160969796755cf48",
    "review.PROMPT": "36dc79644dce7ddefffe69731b16fa28f37fad04987416181bf67ef18e00d654",
    "review.AGREEMENT_REVIEW": "7074f3f93392f40f3784239aa713ebaae5f0e5c4181418da8bec764559e5e848",
    "schema.FINAL": "64e243210fee61c9f301c122728b31fcb8c107159d5265b4aeb8e0a28aa189ed",
    "schema.INTERMEDIATE": "53093b9103f2f0305166885b21a73731c395df19263242d4bf6a3f6157d69fde",
    "schema.EDITORIAL": "3bb4425de545bbef9b14916ded637cb711be1c359ae793f6bb1ea7158d250833",
    "schema.REVIEW": "d7f462644081784d518ceee79d1b519e065da6c05f80e18189007f0590a6daad",
    "schema.FRAGMENT": "61099df33d8d51a13c0fca79c4742020e099adb4601554bd9fab9dd8ac337a68",
}


def current():
    return {
        "synthesis.PROMPT": text_synthesis.PROMPT,
        "synthesis.INTERMEDIATE_PROMPT": text_synthesis.INTERMEDIATE_PROMPT,
        "synthesis.FINAL_PROMPT": text_synthesis.FINAL_PROMPT,
        "editorial.PROMPT": text_editorial.PROMPT,
        "review.PROMPT": text_source_review.PROMPT,
        "review.AGREEMENT_REVIEW": text_source_review.AGREEMENT_REVIEW,
        "schema.FINAL": text_synthesis.FINAL_SCHEMA,
        "schema.INTERMEDIATE": text_synthesis.INTERMEDIATE_SCHEMA,
        "schema.EDITORIAL": text_synthesis.EDITORIAL_SCHEMA,
        "schema.REVIEW": text_source_review.SCHEMA,
        "schema.FRAGMENT": text_fragments.FRAGMENT_SCHEMA,
    }


def test_native_prompts_and_schemas_are_the_checkpoint_ones():
    assert {name: digest(value) for name, value in current().items()} == PINNED


# One native text description sends five requests: discovery, the type request (SPEC-071), the final request,
# source review and the agreement check; each as (system prompt digest, schema digest). The type request's pair is
# new (SPEC-071, Revision 3 changed its text and schema); the other four are those of the checkpoint.
EXPECTED_REQUESTS = [
    ("7964ee0c8512aa4bc4d5cdda53794523b89e70669626db24cd89bb65e854e630",
     "61099df33d8d51a13c0fca79c4742020e099adb4601554bd9fab9dd8ac337a68"),
    ("e7bfde1298b579a4512b863e0c1b97cd47c531bc3ba7ad4c3264b81e56d93b93",
     "143f70afe52607b1707825216a80df4283d3f638076f0d554626d6fff7c622e6"),
    ("dde5e63d740586896a882bde7b45c09b8b9160529847cf8dc58d42ff41c7534f",
     "64e243210fee61c9f301c122728b31fcb8c107159d5265b4aeb8e0a28aa189ed"),
    ("36dc79644dce7ddefffe69731b16fa28f37fad04987416181bf67ef18e00d654",
     "d7f462644081784d518ceee79d1b519e065da6c05f80e18189007f0590a6daad"),
    ("21640d84ef647cfc01691a136fc1cadd676ef140c5ef579995d8906d24e8d5a2",
     "d7f462644081784d518ceee79d1b519e065da6c05f80e18189007f0590a6daad"),
]


def test_native_description_sends_the_checkpoint_requests(tmp_path, monkeypatch):
    text = "Reva: We agree to open the pier on Friday.\n\nMo: Yes, Friday works.\n"
    item, _ = source_item(tmp_path, text.encode())
    sent = []

    def ask(role, system, user, schema, timeout, **_):
        sent.append((digest(system), digest(schema)))
        rows = decoded_rows(user)
        if schema == TYPE_SCHEMA:
            return {"meeting_record": {"gathering": [], "people": [], "date": []}, "doc_type": "article"}
        if "catalog" in schema["properties"]:
            return {"chapters": [], "overview": [], "outcomes": [], "concepts": [], "catalog": None}
        if schema == FRAGMENT_SCHEMA:
            return discovered("Pier", "Opening the pier.", "We agree to open the pier on Friday.")
        answer = synthesized(rows)
        refs = answer["chapters"][0]["evidence"]
        answer["synthesis"]["outcomes"] = [{
            "kind": "agreement", "statement": "The pier opens on Friday.", "evidence": refs,
            "modality": "stated", "certainty": "firm", "attribution": None, "actor": None, "due": None}]
        return answer

    monkeypatch.setattr(Role, "ask", ask)
    assert describe(item, TEXT_ROLE).outcome == "done"
    assert sent == EXPECTED_REQUESTS
