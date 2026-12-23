"""SPEC-327 B3: waiting conversions come before descriptions, and the queue's positions follow. Invented digests only."""

from memory_os.door_store import DoorStore


def store_with(tmp_path):
    store = DoorStore(tmp_path)
    return store


def receive(store, digest, kind="text"):
    store.receive("unused", digest * 64, kind)
    return store.item(digest * 64)["item_id"]


def described_once(store, digest, started=True):
    """An item whose conversion is done and whose description is waiting, one start already spent: a description that ran and failed
    in a way that leaves it due."""
    store.db.execute("UPDATE items SET convert = 'done', describe = 'waiting' WHERE sha256 = ?", (digest * 64,))
    item = store.item(digest * 64)
    if started:
        store.db.execute("INSERT INTO attempts(unit, item_id, epoch, step, released) VALUES (?, ?, ?, 'describe', 0)",
                         (f"{item['item_id']}:d", item["item_id"], item["epoch"]))
    store.db.commit()


def test_two_new_files_are_converted_before_three_descriptions_whatever_their_starts_and_receipt(tmp_path):
    store = store_with(tmp_path)
    for digest in "abc":
        receive(store, digest)
        described_once(store, digest, started=False)
    for digest in "de":
        receive(store, digest)                   # received after the descriptions: later receipts
    taken = []
    for _ in range(2):
        item = store.due()
        taken.append(item["sha256"][0])
        store.db.execute("UPDATE items SET convert = 'done', describe = 'done' WHERE item_id = ?", (item["item_id"],))
        store.db.commit()
    assert taken == ["d", "e"]
    assert store.due()["sha256"][0] in "abc"


def test_the_queue_rows_list_the_conversions_first_as_the_worker_takes_them(tmp_path):
    store = store_with(tmp_path)
    for digest in "abc":
        receive(store, digest)
        described_once(store, digest)
    for digest in "de":
        receive(store, digest)
    rows = store.due_rows()
    assert [row[2][0] for row in rows] == list("deabc")
    assert [row[3] for row in rows[:2]] == ["waiting", "waiting"]


def test_a_held_description_step_still_gives_the_conversions(tmp_path):
    store = store_with(tmp_path)
    receive(store, "a")
    described_once(store, "a")
    receive(store, "b")
    assert store.due(hold_describe=True)["sha256"][0] == "b"
