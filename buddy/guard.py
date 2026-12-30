"""Keeps out whoever keeps guessing, like fail2ban: ten wrong passwords or codes from one address within an hour, and that address
can't sign in for an hour. Each next time it takes four times as long, up to a month.

Only signing in is blocked, so people and desk boxes behind the same address that already have a session or key carry on. Addresses
on your own network are never blocked: that's the way in when it goes wrong. Those still have to wait longer after each wrong password.
"""

import ipaddress
import logging
import threading
import time
from pathlib import Path

from buddy.accounts import Refused
from buddy.store import Store

log = logging.getLogger("buddy.guard")

_SCHEMA = "CREATE TABLE IF NOT EXISTS blocked (address TEXT PRIMARY KEY, until INTEGER NOT NULL, times INTEGER NOT NULL, at INTEGER NOT NULL)"
_WRONG, _WITHIN = 10, 3600
_FIRST, _LONGEST = 3600, 30 * 86400
_REMEMBERED = 90 * 86400  # after this long without another block, the next is a first one again


def visitor(peer: str, told: str) -> str:
    """Whose request this is. Behind a proxy that's in its X-Real-IP header, which only counts from our own network."""
    return _tidy(told) or _tidy(peer) or "?" if _near(peer) else _tidy(peer) or "?"


def _tidy(address: str) -> str:
    """One name for each visitor. With IPv6 people get a whole /64, so that's what counts."""
    try:
        ip = ipaddress.ip_address(address.strip().strip("[]").partition("%")[0])
    except ValueError:
        return ""
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return str(ip) if ip.version == 4 or ip.is_private else str(ipaddress.ip_network((ip, 64), strict=False))


def _attached(routes: str) -> list[ipaddress.IPv4Network]:
    """The networks this machine is on itself, from /proc/net/route. Docker's can be any range, also one that isn't officially private."""
    out = []
    for line in routes.splitlines()[1:]:
        parts = line.split()
        if len(parts) > 7 and parts[7] != "00000000":  # not the way to everywhere else
            number = lambda text: int.from_bytes(bytes.fromhex(text), "little")
            out.append(ipaddress.ip_network((number(parts[1]), str(ipaddress.ip_address(number(parts[7])))), strict=False))
    return out


try:
    _OURS = _attached(Path("/proc/net/route").read_text())
except (OSError, ValueError):
    _OURS = []


def _near(address: str) -> bool:
    try:
        net = ipaddress.ip_network(address.strip().partition("%")[0], strict=False)
    except ValueError:
        return True  # not an address at all, as in tests
    return net.is_private or net.is_loopback or net.is_link_local or any(net.version == 4 and net.subnet_of(ours) for ours in _OURS)


class Guard:
    def __init__(self, store: Store) -> None:
        self._all, self._write = store._all, store._write
        self._write(_SCHEMA)
        self._wrong: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def check(self, address: str) -> None:
        now = int(time.time())
        row = next(iter(self._all("SELECT until FROM blocked WHERE address = ? AND until > ?", address, now)), None)
        if row:
            left = row["until"] - now
            wait = f"{(left + 59) // 60} minutes" if left < 5400 else f"{round(left / 3600)} hours" if left < 2 * 86400 else f"{round(left / 86400)} days"
            raise Refused(429, f"Too many wrong tries from your address. You can try again in about {wait}.")

    def wrong(self, address: str) -> None:
        """A wrong password or code came from there."""
        if _near(address):
            return
        now = time.monotonic()
        with self._lock:
            tries = [t for t in self._wrong.pop(address, []) if now - t < _WITHIN] + [now]
            if len(tries) < _WRONG:
                self._wrong[address] = tries  # at the end, so the oldest go first
                while len(self._wrong) > 5000:
                    del self._wrong[next(iter(self._wrong))]
                return
        now = int(time.time())
        self._write("DELETE FROM blocked WHERE at < ?", now - _REMEMBERED)
        times = next((r["times"] for r in self._all("SELECT times FROM blocked WHERE address = ?", address)), 0) + 1
        until = now + min(_LONGEST, _FIRST * 4 ** min(times - 1, 10))
        self._write("INSERT OR REPLACE INTO blocked (address, until, times, at) VALUES (?, ?, ?, ?)", address, until, times, now)
        log.warning("blocked %s for %d hours after %d wrong passwords or codes", address, (until - now) // 3600, _WRONG)

    def blocked(self) -> list[dict]:
        """For an admin's Settings."""
        return self._all("SELECT address, until, times FROM blocked WHERE until > ? ORDER BY at DESC LIMIT 100", int(time.time()))

    def forgive(self, address: str) -> None:
        with self._lock:
            self._wrong.pop(address, None)
        if not self._write("DELETE FROM blocked WHERE address = ?", address).rowcount:
            raise Refused(404, "That address isn't blocked anymore.")
