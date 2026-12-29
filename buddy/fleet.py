"""Every desk box that has ever connected: which kind it is, its version, and whether it may have this server's version yet.

Nothing is offered to a box until an admin sends it, to one box or to all of them. The box then asks on its own screen.
"""

from buddy import VERSION
from buddy.store import Store

_SCHEMA = """CREATE TABLE IF NOT EXISTS boxes (key INTEGER PRIMARY KEY, model TEXT NOT NULL DEFAULT '', version TEXT NOT NULL DEFAULT '',
  wifi INTEGER NOT NULL DEFAULT 0, sent TEXT NOT NULL DEFAULT '')"""
_EVERYONE = 0  # the row for "all boxes", also those that haven't connected yet


class Fleet:
    def __init__(self, store: Store) -> None:
        self._all, self._write = store._all, store._write
        self._write(_SCHEMA)

    def seen(self, key: int, model: str, version: str, wifi: bool) -> None:
        """A box connected. `wifi`: it can be updated over Wi-Fi."""
        self._write("INSERT INTO boxes (key, model, version, wifi) VALUES (?, ?, ?, ?) ON CONFLICT (key) DO UPDATE SET "
                    "model = excluded.model, version = excluded.version, wifi = excluded.wifi", key, model, version, int(wifi))

    def send(self, key: int | None) -> None:
        """This server's version may go to one box, or with None to all."""
        self._write("INSERT INTO boxes (key, sent) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET sent = excluded.sent", _EVERYONE if key is None else key, VERSION)

    def sent(self, key: int) -> bool:
        return bool(self._all("SELECT 1 FROM boxes WHERE key IN (?, ?) AND sent = ?", key, _EVERYONE, VERSION))

    def boxes(self) -> list[dict]:
        """Those whose key still exists, with whose they are."""
        return self._all("SELECT k.id, k.name, k.user, u.name AS owner, b.model, b.version, b.wifi FROM boxes b JOIN keys k ON k.id = b.key "
                         "JOIN users u ON u.id = k.user WHERE b.version != '' ORDER BY k.id")
