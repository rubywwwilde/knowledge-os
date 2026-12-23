"""SPEC-324, Amendment 1, C3 and test 15: the skipped steps kept in memory equal a query of the store after every kind of change and
after the store is opened again; a rolled-back transaction leaves the set as it was."""

import hashlib

import pytest

from memory_os.door_store import DoorStore

NOTE = {"sha256": "n" * 64, "markdown": "# x\n"}


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def store(tmp_path):
    opened = DoorStore(tmp_path)
    yield opened
    opened.close()


def independent(store):
    """The steps the store says were skipped, read with a query of its own, not the code that keeps the set."""
    found = {}
    for item, convert, describe, why_convert, why_describe in store.db.execute(
            "SELECT item_id, convert, describe, reason, describe_reason FROM items"):
        if convert == "skipped":
            found[(item, "convert")] = why_convert
        if describe == "skipped":
            found[(item, "describe")] = why_describe
    return found


def same(store):
    assert {key: value[1] for key, value in store.skipped.items()} == independent(store)
    return store.skipped


def convert_done(store, sha, path="/x"):
    _, item_id, _, _ = store.receive(path, sha, "text")
    item = store.item(item_id)
    store.finish(item, "u-" + sha[:4], "done", None, "text", NOTE, 1, describe_due=True,
                 provenance={"note_sha256": NOTE["sha256"], "epoch": item["epoch"]})
    return store.item(item_id)


def test_the_set_follows_every_kind_of_change(store, tmp_path):
    item = convert_done(store, digest("a"))
    assert same(store) == {}
    store.finish_description(item, "d1", "skipped", "model_not_configured", None, None, 1, check="image_missing")
    kept = same(store)
    assert list(kept) == [(item["item_id"], "describe")]
    epoch, reason, check, daemon, _ = kept[(item["item_id"], "describe")]
    assert (reason, check, daemon) == ("model_not_configured", "image_missing", "answered")   # a verified missing image is marked
    # a describe-only reopening takes the step out of the set
    assert store.reopen_for_description(item["item_id"]) is not None
    assert same(store) == {}
    again = store.item(item["item_id"])
    store.finish_description(again, "d2", "skipped", "model_not_configured", None, None, 1)
    assert len(same(store)) == 1
    store.restart(item["item_id"])
    assert same(store) == {}
    # a conversion that ends skipped
    other = store.item(store.receive("/y", digest("b"), "text")[1])
    store.finish(other, "c1", "skipped", "unsupported_source", None, None, 1)
    assert list(same(store)) == [(other["item_id"], "convert")]
    # a repeated submission that promotes an `unknown` file
    unknown = store.item(store.receive("/z", digest("c"), "unknown")[1])
    store.finish(unknown, "c2", "skipped", "unsupported_source", None, None, 1)
    assert len(same(store)) == 2
    store.receive("/z.txt", digest("c"), "text")
    assert (unknown["item_id"], "convert") not in same(store)
    held = dict(store.skipped)
    store.close()
    reopened = DoorStore(tmp_path)
    try:
        assert reopened.skipped == held and {k: v[1] for k, v in reopened.skipped.items()} == independent(reopened)
    finally:
        reopened.close()


def test_a_transaction_that_rolls_back_leaves_the_set_as_it_was(store, monkeypatch):
    item = convert_done(store, digest("d"))
    before = dict(store.skipped)

    def broken(*args, **kwargs):
        raise RuntimeError("fictional failure after the update")

    monkeypatch.setattr(store, "_finished_events", broken)
    with pytest.raises(RuntimeError):
        store.finish_description(item, "d1", "skipped", "model_not_configured", None, None, 1)
    assert store.skipped == before == {} and independent(store) == {}


def test_10_the_status_names_skipped_steps_with_their_class_and_check(tmp_path, monkeypatch):
    """A skipped description is a group of its own with the real reason and the check of the newest unit; `no_eligible_text` is no news,
    and `model_not_configured` is left out while no description route is set up at all."""
    from types import SimpleNamespace

    from memory_os.door import Door
    from memory_os.door_health import summary
    from memory_os.door_store import DoorStore
    from test_a5_dependencies import NOTE

    door = Door(tmp_path)
    door.store = store = DoorStore(tmp_path)
    door.roles = SimpleNamespace(effective=SimpleNamespace(text_only=False))
    try:
        for name, reason, check in (("a", "model_not_configured", "image_missing"), ("b", "no_eligible_text", None),
                                    ("c", "egress_not_allowed", None)):
            _, item_id, _, _ = store.receive("/x", name * 64, "text")
            item = store.item(item_id)
            store.finish(item, "u1" + name, "done", None, "text", NOTE, 1, describe_due=True,
                         provenance={"note_sha256": NOTE["sha256"], "epoch": item["epoch"]})
            store.finish_description(store.item(item_id), "u2" + name, "skipped", reason, None, None, 1, check=check)
        monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "synthetic")
        groups = {(g["reason"], g["check"]): g for g in summary(door)["groups"] if g["state"] == "skipped"}
        assert set(groups) == {("model_not_configured", "image_missing"), ("egress_not_allowed", None)}
        monkeypatch.delenv("MEMORY_OS_DSH_PROFILE")
        assert {g["reason"] for g in summary(door)["groups"] if g["state"] == "skipped"} == {"egress_not_allowed"}
    finally:
        store.close()
