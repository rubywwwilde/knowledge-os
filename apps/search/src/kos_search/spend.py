"""The answer's spend ledger (SPEC-091, "Spend"): its own file, `answer_spend.sqlite3`, beside the index.

No rebuild of the index touches it. A reservation is a row written under one `BEGIN IMMEDIATE` transaction that also reads the
day's total, so answers running at once cannot both pass the cap; the settlement replaces the row's amount with the cost. A
row left unsettled by a crash counts at its reservation. The day is the local date at the reservation. Nothing but dates,
amounts and counts is stored.
"""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

FILE = "answer_spend.sqlite3"


def today() -> str:
    return time.strftime("%Y-%m-%d", time.localtime())


class Ledger:
    def __init__(self, directory: Path) -> None:
        self.path = Path(directory) / FILE
        with self._open() as db:
            db.execute("CREATE TABLE IF NOT EXISTS spend (id INTEGER PRIMARY KEY, day TEXT NOT NULL, amount REAL NOT NULL, "
                       "settled INTEGER NOT NULL DEFAULT 0)")
            db.execute("CREATE INDEX IF NOT EXISTS spend_day ON spend (day)")

    def _open(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        db.execute("PRAGMA journal_mode = WAL")
        return _Closing(db)

    def reserve(self, cap_day: float, reservation: float, day: str | None = None) -> tuple[int | None, float, int]:
        """(row, day total before, answers today): the row is None when the total has reached `cap_day`."""
        day = day or today()
        with self._open() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                total, count = db.execute("SELECT coalesce(sum(amount), 0), count(*) FROM spend WHERE day = ?", (day,)).fetchone()
                if total >= cap_day:
                    db.execute("COMMIT")
                    return None, total, count
                row = db.execute("INSERT INTO spend (day, amount, settled) VALUES (?, ?, 0)", (day, reservation)).lastrowid
                db.execute("COMMIT")
                return row, total, count
            except BaseException:
                db.execute("ROLLBACK")
                raise

    def settle(self, row: int, cost: float) -> float:
        """Replace the reservation of `row` with the real cost; the day's total after it."""
        with self._open() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE spend SET amount = ?, settled = 1 WHERE id = ?", (cost, row))
            day = db.execute("SELECT day FROM spend WHERE id = ?", (row,)).fetchone()[0]
            total = db.execute("SELECT coalesce(sum(amount), 0) FROM spend WHERE day = ?", (day,)).fetchone()[0]
            db.execute("COMMIT")
            return total

    def day(self, day: str | None = None) -> tuple[float, int]:
        """(total of the day: settled costs and open reservations, rows)."""
        with self._open() as db:
            total, count = db.execute("SELECT coalesce(sum(amount), 0), count(*) FROM spend WHERE day = ?", (day or today(),)).fetchone()
        return total, count


class _Closing:
    """A connection that closes at the end of its `with` block (sqlite3's own only ends a transaction)."""

    def __init__(self, db: sqlite3.Connection) -> None:
        self.db = db

    def __enter__(self) -> sqlite3.Connection:
        return self.db

    def __exit__(self, *_exc) -> None:
        self.db.close()
