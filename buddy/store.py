"""Everything the buddy remembers, in one SQLite file."""

import re
import sqlite3
import threading
import time
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY, who TEXT NOT NULL, text TEXT NOT NULL, at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS thoughts (id INTEGER PRIMARY KEY, text TEXT NOT NULL, at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS facts (id INTEGER PRIMARY KEY, text TEXT NOT NULL, at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS reminders (id INTEGER PRIMARY KEY, text TEXT NOT NULL, due INTEGER NOT NULL, repeat TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY, list TEXT NOT NULL, text TEXT NOT NULL, at INTEGER NOT NULL);
"""
#: Facts where a new value replaces the old one instead of sitting beside it.
_SINGLE = [re.compile(p, re.I) for p in (r"\bname is\b", r"\bbirthday is\b", r"\blives in\b", r"\bworks (as|at|for)\b",
                                         r"\bfavou?rite (\w+) is\b")]
_STOP = set("the a an and or of to in on at my your his her their is are was be i me you user owner that this it for with "
            "about do did done from list please what s".split())


def words(text: str) -> set[str]:
    out = set()
    for w in re.findall(r"[a-z0-9]+", text.lower()):
        if w not in _STOP:
            out.add(w[:-1] if len(w) > 3 and w.endswith("s") else w)
    return out


class Store:
    def __init__(self, path: "str | Path") -> None:
        # The brain runs in a worker thread while the web page reads and deletes: one lock for all.
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.executescript("PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;" + _SCHEMA)

    def _all(self, sql: str, *args) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._db.execute(sql, args)]

    def _write(self, sql: str, *args) -> sqlite3.Cursor:
        with self._lock, self._db:
            return self._db.execute(sql, args)

    # conversation
    def add_message(self, who: str, text: str) -> dict:
        at = int(time.time())
        return {"id": self._write("INSERT INTO messages (who, text, at) VALUES (?, ?, ?)", who, text, at).lastrowid,
                "who": who, "text": text, "at": at}

    def messages(self, limit: int) -> list[dict]:
        return self._all("SELECT * FROM messages ORDER BY id DESC LIMIT ?", limit)[::-1]

    def message(self, message_id: int) -> dict | None:
        return next(iter(self._all("SELECT * FROM messages WHERE id = ?", message_id)), None)

    def add_thought(self, text: str) -> dict:
        at = int(time.time())
        self._write("INSERT INTO thoughts (text, at) VALUES (?, ?)", text, at)
        return {"text": text, "at": at}

    def thoughts(self, limit: int) -> list[dict]:
        return self._all("SELECT text, at FROM thoughts ORDER BY id DESC LIMIT ?", limit)[::-1]

    # facts
    def facts(self) -> list[dict]:
        return self._all("SELECT id, text, at FROM facts ORDER BY id")

    def add_fact(self, text: str) -> bool:
        """Save a fact. Returns False if it was already known; a changed name etc. is replaced."""
        text = text.strip().rstrip(".")
        new = words(text)
        if not new:
            return False
        for old in self.facts():
            if new <= words(old["text"]):
                return False
            for pattern in _SINGLE:
                a, b = pattern.search(text), pattern.search(old["text"])
                if a and b and words(text[: a.end()]) == words(old["text"][: b.end()]):
                    self.delete("facts", old["id"])
        self._write("INSERT INTO facts (text, at) VALUES (?, ?)", text, int(time.time()))
        return True

    # reminders
    def reminders(self) -> list[dict]:
        return self._all("SELECT * FROM reminders ORDER BY due")

    def add_reminder(self, text: str, due: int, repeat: str = "") -> int:
        return self._write("INSERT INTO reminders (text, due, repeat) VALUES (?, ?, ?)", text, due, repeat).lastrowid

    def move_reminder(self, rid: int, due: int) -> None:
        self._write("UPDATE reminders SET due = ? WHERE id = ?", due, rid)

    # lists
    def items(self) -> list[dict]:
        return self._all("SELECT id, list, text FROM items ORDER BY list, id")

    def add_item(self, list_name: str, text: str) -> bool:
        if any(i["list"] == list_name and i["text"].lower() == text.lower() for i in self.items()):
            return False
        self._write("INSERT INTO items (list, text, at) VALUES (?, ?, ?)", list_name, text, int(time.time()))
        return True

    def delete(self, table: str, row_id: int) -> bool:
        if table not in ("facts", "reminders", "items"):
            raise ValueError(table)
        return self._write(f"DELETE FROM {table} WHERE id = ?", row_id).rowcount > 0


def best_match(rows: list[dict], query: str) -> dict | None:
    """The row sharing the most words with `query`, or None if nothing overlaps."""
    want = words(query)
    scored = [(len(want & words(r["text"])), r) for r in rows]
    score, row = max(scored, key=lambda s: s[0], default=(0, None))
    return row if score else None
