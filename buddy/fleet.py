"""Every desk box that has ever connected: which kind it is, its version, and whether it may have this server's version yet.

Nothing is offered to a box until an admin sends it, to one box or to all of them. The box then asks on its own screen.
"""

from buddy import VERSION
from buddy.store import Store

_SCHEMA = """CREATE TABLE IF NOT EXISTS boxes (key INTEGER PRIMARY KEY, model TEXT NOT NULL DEFAULT '', version TEXT NOT NULL DEFAULT '',
  wifi INTEGER NOT NULL DEFAULT 0, sent TEXT NOT NULL DEFAULT '', idle TEXT NOT NULL DEFAULT 'dim-off', bright INTEGER NOT NULL DEFAULT 100,
  moon INTEGER NOT NULL DEFAULT 0, asleep INTEGER NOT NULL DEFAULT 0)"""
#: What a screen does when nobody has needed boB for a while, and how bright it is otherwise, in percent. The times are in box/src/light.h.
IDLE = {"dim-off": "Dim after 10 minutes, off after an hour", "dim": "Only dim, after 10 minutes", "off": "Turn off after 10 minutes", "on": "Stay on"}
BRIGHT = {100: "Full", 50: "Medium", 20: "Low", 5: "Very low"}
_EVERYONE = 0  # the row for "all boxes", also those that haven't connected yet


class Fleet:
    def __init__(self, store: Store) -> None:
        self._all, self._write = store._all, store._write
        self._write(_SCHEMA)
        have = {c["name"] for c in self._all("PRAGMA table_info(boxes)")}
        if "idle" not in have:  # from before 0.8.7
            self._write("ALTER TABLE boxes ADD COLUMN idle TEXT NOT NULL DEFAULT 'dim-off'")
        if "bright" not in have:
            self._write("ALTER TABLE boxes ADD COLUMN bright INTEGER NOT NULL DEFAULT 100")
        for new in {"moon", "asleep"} - have:  # from before 0.9.1
            self._write(f"ALTER TABLE boxes ADD COLUMN {new} INTEGER NOT NULL DEFAULT 0")

    def seen(self, key: int, model: str, version: str, wifi: bool) -> None:
        """A box connected. `wifi`: it can be updated over Wi-Fi."""
        self._write("INSERT INTO boxes (key, model, version, wifi) VALUES (?, ?, ?, ?) ON CONFLICT (key) DO UPDATE SET "
                    "model = excluded.model, version = excluded.version, wifi = excluded.wifi, asleep = 0", key, model, version, int(wifi))

    def send(self, key: int | None) -> None:
        """This server's version may go to one box, or with None to all."""
        self._write("INSERT INTO boxes (key, sent) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET sent = excluded.sent", _EVERYONE if key is None else key, VERSION)

    def sent(self, key: int) -> bool:
        return bool(self._all("SELECT 1 FROM boxes WHERE key IN (?, ?) AND sent = ?", key, _EVERYONE, VERSION))

    def light(self, key: int) -> dict:
        """Its screen's light, and whether there's a moon on it to tap: that puts it to sleep."""
        row = next(iter(self._all("SELECT idle, bright, moon FROM boxes WHERE key = ?", key)), {"idle": "dim-off", "bright": 100, "moon": 0})
        return {**row, "moon": bool(row["moon"])}

    def set_light(self, key: int, idle: str, bright: int, moon: bool) -> None:
        self._write("UPDATE boxes SET idle = ?, bright = ?, moon = ? WHERE key = ?", idle, bright, int(moon), key)

    def asleep(self, key: int) -> None:
        """It went to sleep, and is until it connects again."""
        self._write("UPDATE boxes SET asleep = 1 WHERE key = ?", key)

    def boxes(self) -> list[dict]:
        """Those whose key still exists, with whose they are."""
        return self._all("SELECT k.id, k.name, k.user, u.name AS owner, b.model, b.version, b.wifi, b.idle, b.bright, b.moon, b.asleep FROM boxes b JOIN keys k ON k.id = b.key "
                         "JOIN users u ON u.id = k.user WHERE b.version != '' ORDER BY k.id")
