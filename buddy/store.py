"""Everything the buddy remembers, in one SQLite file. Each person has their own: `view` gives a store that only sees theirs."""

import copy
import re
import sqlite3
import threading
import time
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY, who TEXT NOT NULL, text TEXT NOT NULL, at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS thoughts (id INTEGER PRIMARY KEY, text TEXT NOT NULL, at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS facts (id INTEGER PRIMARY KEY, text TEXT NOT NULL, at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS reminders (id INTEGER PRIMARY KEY, text TEXT NOT NULL, due INTEGER NOT NULL, repeat TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY, list TEXT NOT NULL, text TEXT NOT NULL, at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS homes (user INTEGER PRIMARY KEY, url TEXT NOT NULL, token TEXT NOT NULL, protect TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS settings (user INTEGER NOT NULL, name TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY (user, name));
"""
DEFAULT_ZONE = "America/New_York"  # until someone's browser, or their settings, say otherwise
_TABLES = ("messages", "thoughts", "facts", "reminders", "items")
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
    def __init__(self, path: "str | Path", user: int = 1) -> None:
        self.user = user
        # The brain runs in a worker thread while the web page reads and deletes: one lock for all.
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.executescript("PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;" + _SCHEMA)
        self._add_users(Path(path))

    def _add_users(self, path: Path) -> None:
        """Memory from before there were accounts goes to the first one, id 1. Keeps a copy of the old file."""
        old = [t for t in _TABLES if not any(c["name"] == "user" for c in self._all(f"PRAGMA table_info({t})"))]
        if any(self._all(f"SELECT 1 FROM {t} LIMIT 1") for t in old):
            backup = path.with_name(path.stem + "-before-accounts.db")
            if not backup.exists():
                backup.touch(mode=0o600)
                to = sqlite3.connect(backup)
                self._db.backup(to)
                to.close()
        for t in old:
            self._write(f"ALTER TABLE {t} ADD COLUMN user INTEGER NOT NULL DEFAULT 1")
        for t in _TABLES:
            self._write(f"CREATE INDEX IF NOT EXISTS {t}_user ON {t} (user)")

    def view(self, user: int) -> "Store":
        """The same file, as `user` sees it."""
        other = copy.copy(self)
        other.user = user
        return other

    def forget_user(self, user: int) -> None:
        with self._lock, self._db:
            for t in (*_TABLES, "homes", "settings", "sessions", "keys", "known", "awaited"):
                self._db.execute(f"DELETE FROM {t} WHERE user = ?", (user,))
            self._db.execute("DELETE FROM users WHERE id = ?", (user,))

    def _all(self, sql: str, *args) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._db.execute(sql, args)]

    def _write(self, sql: str, *args) -> sqlite3.Cursor:
        with self._lock, self._db:
            return self._db.execute(sql, args)

    # conversation
    def add_message(self, who: str, text: str) -> dict:
        at = int(time.time())
        return {"id": self._write("INSERT INTO messages (who, text, at, user) VALUES (?, ?, ?, ?)", who, text, at, self.user).lastrowid,
                "who": who, "text": text, "at": at}

    def messages(self, limit: int) -> list[dict]:
        return self._all("SELECT id, who, text, at FROM messages WHERE user = ? ORDER BY id DESC LIMIT ?", self.user, limit)[::-1]

    def message(self, message_id: int) -> dict | None:
        return next(iter(self._all("SELECT id, who, text, at FROM messages WHERE id = ? AND user = ?", message_id, self.user)), None)

    def news(self, since: int) -> list[dict]:
        """What boB said of his own accord."""
        return self._all("SELECT id, text, at FROM messages WHERE user = ? AND who = 'news' AND at > ? ORDER BY id", self.user, since)

    def add_thought(self, text: str) -> dict:
        at = int(time.time())
        self._write("INSERT INTO thoughts (text, at, user) VALUES (?, ?, ?)", text, at, self.user)
        return {"text": text, "at": at}

    def thoughts(self, limit: int) -> list[dict]:
        return self._all("SELECT text, at FROM thoughts WHERE user = ? ORDER BY id DESC LIMIT ?", self.user, limit)[::-1]

    # facts
    def facts(self) -> list[dict]:
        return self._all("SELECT id, text, at FROM facts WHERE user = ? ORDER BY id", self.user)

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
        self._write("INSERT INTO facts (text, at, user) VALUES (?, ?, ?)", text, int(time.time()), self.user)
        return True

    # reminders
    def reminders(self) -> list[dict]:
        return self._all("SELECT id, text, due, repeat FROM reminders WHERE user = ? ORDER BY due", self.user)

    def add_reminder(self, text: str, due: int, repeat: str = "") -> int:
        return self._write("INSERT INTO reminders (text, due, repeat, user) VALUES (?, ?, ?, ?)", text, due, repeat, self.user).lastrowid

    def move_reminder(self, rid: int, due: int) -> None:
        self._write("UPDATE reminders SET due = ? WHERE id = ? AND user = ?", due, rid, self.user)

    # lists
    def items(self) -> list[dict]:
        return self._all("SELECT id, list, text FROM items WHERE user = ? ORDER BY list, id", self.user)

    def add_item(self, list_name: str, text: str) -> bool:
        if any(i["list"] == list_name and i["text"].lower() == text.lower() for i in self.items()):
            return False
        self._write("INSERT INTO items (list, text, at, user) VALUES (?, ?, ?, ?)", list_name, text, int(time.time()), self.user)
        return True

    # how they like boB
    def setting(self, name: str) -> str:
        return next((r["value"] for r in self._all("SELECT value FROM settings WHERE user = ? AND name = ?", self.user, name)), "")

    def set_setting(self, name: str, value: str) -> None:
        self._write("INSERT OR REPLACE INTO settings (user, name, value) VALUES (?, ?, ?)", self.user, name, value)

    def zone(self) -> ZoneInfo:
        try:
            return ZoneInfo(self.setting("timezone") or DEFAULT_ZONE)
        except (ValueError, OSError, ZoneInfoNotFoundError):
            return ZoneInfo(DEFAULT_ZONE)

    # Home Assistant
    def home(self) -> dict | None:
        """{"url", "token", "protect"}, or None if this person hasn't connected one. The token never goes to a browser."""
        return next(iter(self._all("SELECT url, token, protect FROM homes WHERE user = ? AND url != ''", self.user)), None)

    def set_home(self, url: str, token: str, protect: str) -> None:
        """Empty strings disconnect it. The row stays, so `offer_home` doesn't bring an old one back."""
        self._write("INSERT OR REPLACE INTO homes (user, url, token, protect) VALUES (?, ?, ?, ?)", self.user, url, token, protect)

    def offer_home(self, url: str, token: str, protect: str) -> bool:
        """The same, but only for someone who has never had one."""
        return self._write("INSERT OR IGNORE INTO homes (user, url, token, protect) VALUES (?, ?, ?, ?)",
                           self.user, url, token, protect).rowcount > 0

    def delete(self, table: str, row_id: int) -> bool:
        if table not in ("facts", "reminders", "items"):
            raise ValueError(table)
        return self._write(f"DELETE FROM {table} WHERE id = ? AND user = ?", row_id, self.user).rowcount > 0


def best_match(rows: list[dict], query: str) -> dict | None:
    """The row sharing the most words with `query`, or None if nothing overlaps."""
    want = words(query)
    scored = [(len(want & words(r["text"])), r) for r in rows]
    score, row = max(scored, key=lambda s: s[0], default=(0, None))
    return row if score else None
