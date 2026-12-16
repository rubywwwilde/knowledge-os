"""Run by the interpreter of apps/search (its own locked environment), not by this module's: it loads search's code by its
path, cuts a note with `cut_note`, indexes it as search does (`Index.replace_note`) and finds it by its words (`by_words`
over `query_stems`, the lexical leg of a search; no model). Arguments: search's `src` folder, the note file, the query.
Prints one JSON line: the cut's unit count and refusal, and the text of every unit the words query returned."""

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, sys.argv[1])
from kos_search.cut import cut_note  # noqa: E402
from kos_search.store import Index  # noqa: E402
from kos_search.textproc import query_stems  # noqa: E402

raw = Path(sys.argv[2]).read_bytes()
cut = cut_note(raw)
with tempfile.TemporaryDirectory() as folder:
    index = Index(Path(folder)).open()
    index.replace_note("c" * 64, "n" * 64, 1, len(raw), cut)
    hits = index.by_words(query_stems(sys.argv[3]), None, 20)
    rows = index.doc_rows([doc for doc, _ in hits])
    units = index.unit_rows([("c" * 64, row["unit_id"]) for row in rows.values() if row["unit_id"]])
    found = sorted({row["text"] for row in units.values()})
    index.close()
print(json.dumps({"units": len(cut.units), "refusal": cut.refusal, "found": found}))
