"""A stand for the preview, the apply and the fills (SPEC-074 slices 5 and 6): invented notes run staged with injected answers
on the fake Lake, entries accepted through the inbox commands, then `types preview` and `types apply` through the entry point."""

from __future__ import annotations

import json

from fakelake import FakeLake  # noqa: F401

from kos_graph import cli, fault
from kos_graph.extraction.index import ObjectIndex
from kos_graph.store import Store

from extraction_support import StubReader, link, make_note, obj
from helpers import Env
from staged_support import hand_off, links, proposal, roots, staged_note

URL = "http://127.0.0.1:1/mcp"
BY = ["--by", "tester", "--basis", "invented"]


def cid(n: int) -> str:
    return "sha256:" + str(n) * 64


def body(concept: str, extra: str = "") -> str:
    return f"# Заметка\n\n{concept} описано в тексте.\n\nИрина Веснина автор.{extra}"


def quotes(concept: str) -> tuple:
    return f"{concept} описано в тексте.", "Ирина Веснина автор."


def run(args, lake, capsys):
    capsys.readouterr()
    code = cli.main(args, transport=lake)
    out = capsys.readouterr()
    return code, out.out, out.err


def last(out):
    return json.loads(out.strip().splitlines()[-1])


def make_stand(tmp_path, concepts, *, with_link=True, level=4):
    """One staged run (handed off) for each concept name, each note naming the concept as an instance of a proposed `Concept`, the
    person `Ирина Веснина` (a Person) and, when asked, a proposed link `Developed by` from the concept to the person."""
    env = Env(tmp_path, level=level)
    with env.store.tx():
        ObjectIndex(env.store).add_object("person", "Берик Нурланов", ["я"], run=None, owner=True)
    reader = StubReader()
    for n, concept in enumerate(concepts, 1):
        q_c, q_p = quotes(concept)
        raw = make_note(reader, f"t{n}", body(concept), doc_type="note", title=f"Заметка {n}")
        r = roots(proposal("tp", "root", "Concept", "An idea named in a text.", q_c), obj("c1", "tp", concept, q_c),
                  obj("p1", "person", "Ирина Веснина", q_p))
        answers = {"roots": r, "links": links(*([proposal("lp", "link", "Developed by", "Who coined an idea.", q_c),
                                                 link("l1", "lp", "c1", "p1", q_c)] if with_link else []))}
        p, outcome = staged_note(env, reader, raw, cid(n), answers, file=f"F{n}", modified=f"2026-11-0{n}T12:00:00.000Z")
        assert outcome.result == "handoff", outcome
        hand_off(env, p, outcome)
    path = str(tmp_path / "store")
    env.store.close()
    return env, path


def accept_all(data, lake, capsys, *, link=True):
    code, out, err = run(["inbox", "accept", "--data", data, "--entry", "P-0001", *BY], lake, capsys)
    assert code == 0, out
    if link:
        code, out, err = run(["inbox", "accept", "--data", data, "--entry", "P-0002", "--key", "developed_by", *BY], lake, capsys)
        assert code == 0, out


def preview(data, lake, capsys, *more):
    code, out, err = run(["types", "preview", "--data", data, "--json", *more], lake, capsys)
    assert code == 0, out
    return json.loads(out)


def apply(data, lake, capsys, digest, *more, code_expected=0):
    code, out, err = run(["types", "apply", "--data", data, "--mcp", URL, "--test-lake", "--preview", digest, *BY,
                          "--today", "2026-11-12", *more], lake, capsys)
    assert code == code_expected, (code, out, err[-2000:])
    return last(out), err


def rows(data, sql, args=()):
    s = Store.open(data, write=False)
    try:
        return s.q(sql, args)
    finally:
        s.close()
