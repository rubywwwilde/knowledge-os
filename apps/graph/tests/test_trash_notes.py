"""SPEC-094 AC-8: the graph's run takes nothing of a note in the trash. The fake Lake answers as the server does for a file in the
trash (apps/server `read_note`, `processing`, `list_objects`): no note for it, nothing of it in `processing`'s versions, its ID in
`inTrash`. The graph is unchanged; the server's rule covers it."""

import json

import pytest

from test_extraction_cli import NOTE, NOTE_ID, NoteLake, URL, answer as _answer, last, process, run  # noqa: F401
from kos_graph.store import Store

X = "sha256:" + "a" * 64          # held by file A only, in the trash
Y = "sha256:" + "b" * 64          # held by B1 (in the trash) and B2
# B1 sorts before B2: if `processing` still listed B1, `file_of`, which takes the smallest file ID, would name it.
A, B1, B2 = "F-a", "F-b1", "F-b2"
MODIFIED = "2027-01-15T09:30:00.000Z"


class TrashLake(NoteLake):
    def __init__(self):
        super().__init__()
        self.files = {B2: (Y, MODIFIED)}                                   # the files outside the trash
        self.in_trash = {A: X, B1: Y}
        self.modified_asked = []

    def _all(self):
        return {**{f: c for f, (c, _) in self.files.items()}, **self.in_trash}

    def call_raw(self, tool, args):
        self.calls.append((tool, dict(args)))
        assert tool == "read_note"
        content = args["contentId"]
        held_open = [f for f, (c, _) in self.files.items() if c == content]
        if not held_open and content in self.in_trash.values():
            body = {"found": False, "reason": "file_trashed", "contentId": content}
            return {"content": [{"type": "text", "text": json.dumps(body)}]}
        if content != Y:
            body = {"found": False, "reason": "no_note"}
            return {"content": [{"type": "text", "text": json.dumps(body)}]}
        data = NOTE
        offset = args.get("offset", 0)
        page = data[offset:offset + args["maxBytes"]]
        nxt = offset + len(page) if offset + len(page) < len(data) else None
        body = {"found": True, "note": {"contentId": NOTE_ID, "bytes": len(data), "epoch": self.epoch}, "state": self.state,
                "final": self.final, "page": {"offset": offset, "bytes": len(page), "next": nxt}}
        return {"content": [{"type": "text", "text": json.dumps(body)}, {"type": "text", "text": page.decode()}]}

    def t_processing(self, fileIds=None, contentIds=None):
        versions, in_trash = [], []
        for f in fileIds or []:
            if f in self.in_trash:
                in_trash.append(f)
            elif f in self.files:
                versions.append({"fileId": f, "contentId": self.files[f][0], "state": self.state, "final": self.final})
        for c in contentIds or []:
            held = sorted(f for f, (cc, _) in self.files.items() if cc == c)
            versions += [{"fileId": f, "contentId": c, "state": self.state, "final": self.final} for f in held]
            if not held and c in self.in_trash.values():
                in_trash.append(c)
        return {"versions": versions, "notHeld": [], "inTrash": in_trash}

    def t_get_object(self, id):
        self.modified_asked.append(id)
        return super().t_get_object(id)


@pytest.fixture
def stand(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    lake = TrashLake()
    data = str(tmp_path / "s")
    assert run(["lake", "mark-test", "--url", URL, "--data", data, "--new-empty-lake"], lake, capsys)[0] == 0
    assert run(["owner", "--data", data, "--name", "Owner Invented", "--alias", "I"], lake, capsys)[0] == 0
    return lake, data


def test_a_content_whose_every_file_is_in_the_trash_is_skipped_no_note_with_no_model_request(stand, capsys):
    lake, data = stand
    code, out, err = process(lake, data, capsys, "--content-id", X)
    assert code == 0 and last(out)["skipped"] == 1
    assert "[NOTE_RUN_SKIPPED]" in err and "reason=no_note" in err
    assert "MODEL_CALL_SENT" not in err and "NOTE_READ" not in err
    assert Store.open(data, write=False).q("SELECT COUNT(*) AS n FROM run_runs")[0]["n"] == 0


def test_all_plans_only_the_content_a_file_outside_the_trash_holds_and_names_that_file(stand, capsys, monkeypatch):
    lake, data = stand
    monkeypatch.delenv("KOS_MODELS_CONFIG")                 # no model here: the note that is read ends not_done, as in the neighbouring test
    code, out, err = process(lake, data, capsys, "--all")
    assert last(out)["notes"] == 1 and "MODEL_CALL_SENT" not in err
    reads = [args["contentId"] for tool, args in lake.calls if tool == "read_note"]
    assert set(reads) == {Y}
    # The file named as the note's source is the one outside the trash; the one in the trash is never asked about.
    assert lake.modified_asked == [B2]
    assert B1 not in json.dumps([call for call in lake.calls if call[0] == "get_object"])
