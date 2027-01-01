"""Who may use boB: people, their signed-in browsers, their devices' keys, and what each is allowed to do.

Passwords are stored as slow scrypt hashes. Session cookies and device keys are long random values, stored only as
SHA-256 hashes: someone who copies the database can't sign in with what's in it.
"""

import base64
import hashlib
import hmac
import logging
import re
import secrets
import sqlite3
import threading
import time
import unicodedata
from dataclasses import dataclass

from buddy.store import Store

log = logging.getLogger("buddy.accounts")

#: What an admin can switch on per person. To add one: put it here, then check `who.can("its name")` where it matters.
#: Admins can do everything here.
PERMISSIONS = {"home": "Use Home Assistant", "devices": "Connect their own devices"}
#: The ones that make sense for a device key.
KEY_PERMISSIONS = {k: v for k, v in PERMISSIONS.items() if k != "devices"}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, login TEXT NOT NULL UNIQUE,
  password TEXT NOT NULL, admin INTEGER NOT NULL DEFAULT 0, permissions TEXT NOT NULL DEFAULT '', at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (hash TEXT PRIMARY KEY, user INTEGER NOT NULL, remember INTEGER NOT NULL, at INTEGER NOT NULL, seen INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS keys (id INTEGER PRIMARY KEY AUTOINCREMENT, hash TEXT NOT NULL UNIQUE, user INTEGER NOT NULL, name TEXT NOT NULL,
  permissions TEXT NOT NULL DEFAULT '', at INTEGER NOT NULL, seen INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS known (hash TEXT NOT NULL, user INTEGER NOT NULL, seen INTEGER NOT NULL, PRIMARY KEY (hash, user));
"""
REMEMBER = 90 * 86400  # a remembered browser stays signed in until it's unused for this long
_BRIEF = 12 * 3600  # the same, without "keep me signed in"
_COST = (15, 8, 3)  # scrypt: log2(N), r, p. About 32 MB and a fraction of a second per try
_MIN_PASSWORD, _MAX_PASSWORD = 10, 200
_MAX_KEYS = 20
_MAX_PEOPLE = 50  # that can join by themselves
_FREE_TRIES, _LONGEST_WAIT = 5, 900
_FROM_ALL = 30  # wrong passwords an hour for one name, from everywhere together


class Refused(Exception):
    """Something the person asked for isn't allowed. `message` is shown to them."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status, self.message = status, message


class Wrong(Refused):
    """A wrong password or code. guard.py counts these."""

    def __init__(self, message: str) -> None:
        super().__init__(403, message)


@dataclass(frozen=True)
class Who:
    """Whoever is behind one request."""
    user: int
    name: str
    admin: bool
    permissions: frozenset[str]
    hash: str  # of the cookie or key they came with
    device: str = ""  # the key's name, if it's a device
    key: int = 0  # and its number

    def can(self, permission: str) -> bool:
        return permission in self.permissions


def _sha(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _scrypt(password: str, salt: bytes, cost: tuple[int, int, int]) -> bytes:
    password = unicodedata.normalize("NFKC", password)  # the same accented letter can be typed two ways
    return hashlib.scrypt(password.encode("utf-8", "surrogatepass"), salt=salt, n=2 ** cost[0], r=cost[1], p=cost[2],
                          maxmem=128 * 1024 * 1024, dklen=32)


def _login(name: str) -> str:
    return unicodedata.normalize("NFKC", name).strip().casefold()


def _split(permissions: str) -> frozenset[str]:
    return frozenset(PERMISSIONS).intersection(permissions.split(","))


class Accounts:
    def __init__(self, store: Store) -> None:
        self._store, self._all, self._write = store, store._all, store._write
        with store._lock:
            store._db.executescript(_SCHEMA)
        self._hashing, self._waiting = threading.Lock(), threading.BoundedSemaphore(6)
        self._tries: dict[tuple[str, str], tuple[int, float, float]] = {}  # count, locked until, last try
        self._everywhere: dict[str, list[float]] = {}  # by name, when it was wrong, from any address
        self._tries_lock = threading.Lock()
        self._nobody = self._hash("nobody's password")  # checked for unknown names, so they take as long as real ones
        #: Needed once, to make the first account: proves you can read the server's log.
        self.setup_code = secrets.token_hex(8) if self.empty() else ""

    def empty(self) -> bool:
        return not self._all("SELECT 1 FROM users LIMIT 1")

    # --- passwords ---

    def _hash(self, password: str) -> str:
        salt = secrets.token_bytes(16)
        with self._hashing:
            made = _scrypt(password, salt, _COST)
        return "$".join(["scrypt", *map(str, _COST), base64.b64encode(salt).decode(), base64.b64encode(made).decode()])

    def _matches(self, password: str, stored: str) -> bool:
        _, n, r, p, salt, want = stored.split("$")
        if not self._waiting.acquire(blocking=False):  # a flood of guesses can't tie up the server
            raise Refused(503, "Busy right now. Try again in a moment.")
        try:
            with self._hashing:
                got = _scrypt(password[:_MAX_PASSWORD], base64.b64decode(salt), (int(n), int(r), int(p)))
        finally:
            self._waiting.release()
        return hmac.compare_digest(got, base64.b64decode(want))

    def _count_try(self, address: str, login: str) -> None:
        """Counted before checking, so many guesses sent at once don't slip through."""
        key, now = (address, login[:64]), time.monotonic()
        with self._tries_lock:
            count, until, last = self._tries.pop(key, (0, 0.0, now))
            if now < until:
                self._tries[key] = (count, until, last)
                wait = int(until - now) + 1
                raise Refused(429, f"Too many tries. Wait {wait} seconds." if wait < 90 else f"Too many tries. Wait {wait // 60 + 1} minutes.")
            if now - last > 2 * _LONGEST_WAIT:
                count = 0
            count += 1
            pause = min(_LONGEST_WAIT, 30 * 2 ** min(count - _FREE_TRIES, 10)) if count >= _FREE_TRIES else 0
            self._tries[key] = (count, now + pause, now)
            while len(self._tries) > 2000:
                self._tries.pop(next(iter(self._tries)))

    def _forgive(self, address: str, login: str) -> None:
        with self._tries_lock:
            self._tries.pop((address, login[:64]), None)

    # --- signing in ---

    def setup(self, code: str, name: str, password: str, address: str) -> str:
        """Make the first account, an admin. Everything boB already remembers becomes theirs."""
        if not self.empty():
            raise Refused(409, "boB is already set up. Reload the page to sign in.")
        self._count_try(address, "\0setup")
        if not self.setup_code or not hmac.compare_digest(code.strip().lower().encode(), self.setup_code.encode()):
            raise Wrong("That isn't the setup code. Look for it in boB's log.")
        name, hashed = good_name(name), self._hash(good_password(password))
        # Id 1 owns what was saved before there were accounts. One statement, so only one person can ever win.
        done = self._write("INSERT INTO users (id, name, login, password, admin, at) SELECT 1, ?, ?, ?, 1, ? WHERE NOT EXISTS (SELECT 1 FROM users)",
                           name, _login(name), hashed, int(time.time()))
        if not done.rowcount:
            raise Refused(409, "boB is already set up. Reload the page to sign in.")
        self.setup_code = ""
        self._forgive(address, "\0setup")
        log.info("the first account is ready")
        return self.start(1, True)

    def _not_everywhere(self, login: str) -> None:
        """Many addresses guessing one password together. Whoever it belongs to can still come in from a browser they used before."""
        now = time.monotonic()
        with self._tries_lock:
            tries = [t for t in self._everywhere.pop(login[:64], []) if now - t < 3600]
            if tries:
                self._everywhere[login[:64]] = tries
        if len(tries) >= _FROM_ALL:
            raise Refused(429, "Too many wrong passwords for that name. Try again in an hour, or use a browser you've signed in with before.")

    def _wrong_somewhere(self, login: str) -> None:
        with self._tries_lock:
            self._everywhere[login[:64]] = [*self._everywhere.pop(login[:64], []), time.monotonic()][-_FROM_ALL:]
            while len(self._everywhere) > 2000:
                del self._everywhere[next(iter(self._everywhere))]

    def check(self, name: str, password: str, address: str, known: str = "") -> int:
        """Whose name and password this is. That may not be enough to come in: see signin.py. `known`: this browser's cookie for `knows`."""
        login = _login(name)
        user = self.find(name)
        if not (user and self.knows(known, user)):
            self._not_everywhere(login)
        self._count_try(address, login)
        row = next(iter(self._all("SELECT id, password FROM users WHERE login = ?", login)), None)
        if not self._matches(password, row["password"] if row else self._nobody) or row is None:
            log.warning("wrong name or password from %s", address)
            self._wrong_somewhere(login)
            raise Wrong("Wrong name or password.")
        self._forgive(address, login)
        return row["id"]

    def start(self, user: int, remember: bool) -> str:
        token, now = secrets.token_urlsafe(32), int(time.time())
        self._write("DELETE FROM sessions WHERE seen < ? - CASE remember WHEN 1 THEN ? ELSE ? END", now, REMEMBER, _BRIEF)
        self._write("INSERT INTO sessions (hash, user, remember, at, seen) VALUES (?, ?, ?, ?, ?)", _sha(token), user, int(remember), now, now)
        return token

    # Browsers that have shown a code from someone's email. More than one person can use the same browser.

    def knows(self, token: str, user: int) -> bool:
        hashed, now = _sha(token), int(time.time())
        return self._write("UPDATE known SET seen = ? WHERE hash = ? AND user = ? AND seen > ?", now, hashed, user, now - REMEMBER).rowcount > 0

    def know(self, old: str, user: int) -> str:
        """A new cookie for this browser, which replaces the one it had."""
        token, now = secrets.token_urlsafe(32), int(time.time())
        self._write("DELETE FROM known WHERE seen < ? OR (hash = ? AND user = ?)", now - REMEMBER, _sha(old), user)
        self._write("UPDATE known SET hash = ? WHERE hash = ?", _sha(token), _sha(old))
        self._write("INSERT INTO known (hash, user, seen) VALUES (?, ?, ?)", _sha(token), user, now)
        return token

    def remembered(self, who: Who) -> bool:
        return bool(self._all("SELECT 1 FROM sessions WHERE hash = ? AND remember = 1", who.hash))

    def sign_out(self, who: Who) -> None:
        self._write("DELETE FROM sessions WHERE hash = ?", who.hash)

    def sign_out_others(self, who: Who) -> None:
        self._write("DELETE FROM sessions WHERE user = ? AND hash != ?", who.user, who.hash)
        self._write("DELETE FROM known WHERE user = ?", who.user)

    # --- who is this? Looked up every time, so removing access works at once ---

    def by_session(self, token: str) -> Who | None:
        return self._session(_sha(token))

    def by_key(self, token: str) -> Who | None:
        return self._key(_sha(token))

    def fresh(self, who: Who) -> Who | None:
        """`who` as they are now: None if they were signed out, removed or lost their key."""
        return self._key(who.hash) if who.device else self._session(who.hash)

    def _session(self, hashed: str) -> Who | None:
        now = int(time.time())
        row = next(iter(self._all("SELECT s.remember, s.seen, u.* FROM sessions s JOIN users u ON u.id = s.user WHERE s.hash = ?", hashed)), None)
        if row is None or now - row["seen"] > (REMEMBER if row["remember"] else _BRIEF):
            return None
        if now - row["seen"] > 600:
            self._write("UPDATE sessions SET seen = ? WHERE hash = ?", now, hashed)
        return Who(row["id"], row["name"], bool(row["admin"]), _allowed(row), hashed)

    def _key(self, hashed: str) -> Who | None:
        now = int(time.time())
        row = next(iter(self._all("SELECT k.id AS key, k.name AS device, k.permissions AS wanted, k.seen, u.* FROM keys k JOIN users u ON u.id = k.user WHERE k.hash = ?", hashed)), None)
        if row is None or "devices" not in _allowed(row):
            return None
        if now - row["seen"] > 60:
            self._write("UPDATE keys SET seen = ? WHERE hash = ?", now, hashed)
        # Never more than its owner can do, and never an admin.
        return Who(row["id"], row["name"], False, _allowed(row) & _split(row["wanted"]) & frozenset(KEY_PERMISSIONS), hashed, row["device"], row["key"])

    # --- your own account ---

    def confirm_password(self, who: Who, password: str, address: str) -> None:
        """Before changing how someone gets in: a browser left open isn't enough for that."""
        self._count_try(address, f"\0change{who.user}")
        row = self._all("SELECT password FROM users WHERE id = ?", who.user)[0]
        if not self._matches(password, row["password"]):
            raise Refused(403, "That isn't your current password.")
        self._forgive(address, f"\0change{who.user}")

    def change_password(self, who: Who, old: str, new: str, address: str) -> None:
        self.confirm_password(who, old, address)
        self._write("UPDATE users SET password = ? WHERE id = ?", self._hash(good_password(new)), who.user)
        self.sign_out_others(who)

    def keys(self, who: Who) -> list[dict]:
        return [{**k, "permissions": sorted(_split(k["permissions"]))} for k in
                self._all("SELECT id, name, permissions, at, seen FROM keys WHERE user = ? ORDER BY id", who.user)]

    def add_key(self, who: Who, name: str, permissions: object) -> str:
        """A new device key. This is the only time it can be seen."""
        if not who.can("devices"):
            raise Refused(403, "You can't connect devices. Ask an admin to allow it.")
        if len(self.keys(who)) >= _MAX_KEYS:
            raise Refused(409, "That's a lot of devices. Remove one first.")
        wanted = _good_permissions(permissions, KEY_PERMISSIONS)
        if not wanted <= who.permissions:
            raise Refused(403, "A device can't be allowed more than you are.")
        token = "bob_" + secrets.token_urlsafe(32)
        self._write("INSERT INTO keys (hash, user, name, permissions, at) VALUES (?, ?, ?, ?, ?)",
                    _sha(token), who.user, good_name(name), ",".join(sorted(wanted)), int(time.time()))
        return token

    def rename_key(self, who: Who, key: int, name: str) -> None:
        if not self._write("UPDATE keys SET name = ? WHERE id = ? AND user = ?", good_name(name), key, who.user).rowcount:
            raise Refused(404, "I don't know that device.")

    def delete_key(self, who: Who, key: int) -> None:
        if not self._write("DELETE FROM keys WHERE id = ? AND user = ?", key, who.user).rowcount:
            raise Refused(404, "That device is already gone.")

    # --- other people, for admins ---

    def people(self) -> list[dict]:
        return [{"id": u["id"], "name": u["name"], "admin": bool(u["admin"]), "permissions": sorted(_allowed(u))}
                for u in self._all("SELECT * FROM users ORDER BY id")]

    def add_person(self, who: Who, name: str, password: str, permissions: object) -> int:
        _admins_only(who)
        name, wanted = good_name(name), _good_permissions(permissions, PERMISSIONS)
        return self._add(name, self._hash(good_password(password)), wanted)

    def may_join(self, name: str, password: str) -> str:
        """For someone making their own account: the name as it will be saved."""
        name = good_name(name)
        good_password(password)
        if self.find(name):
            raise Refused(409, "Someone already has that name.")
        if len(self.people()) >= _MAX_PEOPLE:
            raise Refused(409, "It's full here. Ask whoever runs this server.")
        return name

    def hash(self, password: str) -> str:
        return self._hash(password)

    def join(self, name: str, hashed: str) -> int:
        """Like anyone new, they're allowed nothing extra until an admin says so."""
        return self._add(name, hashed, frozenset())

    def _add(self, name: str, hashed: str, permissions: frozenset[str]) -> int:
        try:
            return self._write("INSERT INTO users (name, login, password, permissions, at) VALUES (?, ?, ?, ?, ?)", name, _login(name),
                               hashed, ",".join(sorted(permissions)), int(time.time())).lastrowid
        except sqlite3.IntegrityError:
            raise Refused(409, "Someone already has that name.") from None

    def change_person(self, who: Who, user: int, *, permissions: object = None, admin: object = None, password: object = None) -> None:
        _admins_only(who)
        self._other(who, user)  # there is always an admin left: the one doing this
        if permissions is not None:
            self._write("UPDATE users SET permissions = ? WHERE id = ?", ",".join(sorted(_good_permissions(permissions, PERMISSIONS))), user)
        if isinstance(admin, bool):
            self._write("UPDATE users SET admin = ? WHERE id = ?", int(admin), user)
        if password is not None:
            self.set_password(user, password)

    def set_password(self, user: int, password: object) -> None:
        """Without the old one. Signs them out everywhere."""
        self._write("UPDATE users SET password = ? WHERE id = ?", self._hash(good_password(password)), user)
        self._write("DELETE FROM sessions WHERE user = ?", user)
        self._write("DELETE FROM known WHERE user = ?", user)

    def delete_person(self, who: Who, user: int) -> None:
        """The account, and everything boB remembers for them."""
        _admins_only(who)
        self._other(who, user)
        self._store.forget_user(user)

    def _other(self, who: Who, user: int) -> None:
        if user == who.user:
            raise Refused(409, "You can't do that to your own account.")
        if not self._all("SELECT 1 FROM users WHERE id = ?", user):
            raise Refused(404, "That person is already gone.")

    def find(self, name: str) -> int | None:
        return next((u["id"] for u in self._all("SELECT id FROM users WHERE login = ?", _login(name))), None)


def _allowed(user: dict) -> frozenset[str]:
    return frozenset(PERMISSIONS) if user["admin"] else _split(user["permissions"])


def _admins_only(who: Who) -> None:
    if not who.admin:
        raise Refused(403, "Only an admin can do that.")


def good_name(name: object) -> str:
    name = unicodedata.normalize("NFKC", name).strip() if isinstance(name, str) else ""
    if not re.fullmatch(r"\w[\w .'’-]{0,31}", name):
        raise Refused(400, "Pick a name of up to 32 letters, numbers and spaces.")
    return name


def good_password(password: object) -> str:
    if not isinstance(password, str) or not _MIN_PASSWORD <= len(password) <= _MAX_PASSWORD:
        raise Refused(400, f"Use a password of at least {_MIN_PASSWORD} characters. A few random words work well.")
    return password


def _good_permissions(permissions: object, known: dict[str, str]) -> frozenset[str]:
    if not isinstance(permissions, list) or not all(isinstance(p, str) and p in known for p in permissions):
        raise Refused(400, "I don't know that permission.")
    return frozenset(permissions)
