"""Private, transactionally fenced staging for an interrupted media conversion."""

import json


class Checkpoints:
    def __init__(self, store, item, unit, lock):
        self.store, self.item, self.unit, self.lock = store, item, unit, lock
        self.key = (item["item_id"], item["epoch"])

    def load(self):
        with self.lock:
            self.store.require_unit(self.item, self.unit, "convert")
            if self.store.db.execute(
                "SELECT COALESCE(SUM(length(CAST(payload AS BLOB))),0) FROM speech_checkpoints"
                " WHERE item_id=? AND epoch=?", self.key,
            ).fetchone()[0] > 36 * 1024**2:
                return [{}]
            rows = self.store.db.execute(
                "SELECT core, payload FROM speech_checkpoints WHERE item_id=? AND epoch=? ORDER BY core",
                self.key,
            )
            result = []
            for ordinal, payload in rows:
                try:
                    record = json.loads(payload)
                    if not isinstance(record, dict) or record.get("core") != ordinal:
                        raise ValueError
                except (ValueError, TypeError):
                    # A malformed row must reach the runtime's all-or-nothing validation.
                    return [{}]
                result.append(record)
            return result

    def commit(self, record):
        core = record["core"]
        if type(core) is not int or not 0 <= core < 4096:
            raise ValueError("media_limit")
        with self.lock, self.store.db:
            self.store.db.execute("BEGIN IMMEDIATE")
            self.store.require_unit(self.item, self.unit, "convert")
            self.store.db.execute(
                "INSERT INTO speech_checkpoints(item_id, epoch, core, payload) VALUES(?,?,?,?)",
                (*self.key, core, json.dumps(record, ensure_ascii=False, separators=(",", ":"))),
            )

    def invalidate(self):
        with self.lock, self.store.db:
            self.store.db.execute("BEGIN IMMEDIATE")
            self.store.require_unit(self.item, self.unit, "convert")
            self.store.db.execute("DELETE FROM speech_checkpoints WHERE item_id=? AND epoch=?", self.key)
