"""Signing in with a code from your email, and getting back in with one when you forgot your password.

A code is six digits, works once, for ten minutes and a few tries, and only together with the ticket the browser that asked
for it was given. Codes and tickets are only kept in memory: after a restart people just ask for a new one.

A code is asked for on browsers boB doesn't know yet. Desk boxes have their own keys, and aren't asked.
"""

import hashlib
import hmac
import json
import logging
import re
import secrets
import threading
import time
from dataclasses import dataclass, field

from buddy import letters
from buddy.accounts import Accounts, Refused, Who, Wrong, good_password
from buddy.mail import ADDRESS, Mail, MailError
from buddy.store import Store

log = logging.getLogger("buddy.signin")

_MINUTES, _TRIES = 10, 5
_AN_HOUR = {"sign_in": 6, "confirm": 6, "forgot": 3, "sign_up": 3}  # emails per person, for each reason
_NEWCOMERS = 10  # emails an hour to people signing up, all together: anyone can type anyone's address there
_MOST_WAITING = 500
_BACKUPS = 8
_LETTERS = "ABCDEFGHJKMNPQRSTVWXYZ23456789"  # none that look alike


@dataclass
class _Waiting:
    """Someone who still has to type a code."""
    why: str  # one of _AN_HOUR
    user: int  # 0: nobody. For a name that doesn't exist, so that it looks the same
    address: str = ""
    remember: bool = False
    name: str = ""  # of someone signing up, with the hash of their password
    password: str = ""
    code: str = ""
    tries: int = 0
    until: float = field(default_factory=lambda: time.monotonic() + _MINUTES * 60)


class SignIn:
    """Everything returned here goes to the browser, except "token" and "known": those become cookies."""

    def __init__(self, store: Store, accounts: Accounts, mail: Mail, name: str) -> None:
        self._store, self._accounts, self._mail, self._name = store, accounts, mail, name
        self._waiting: dict[str, _Waiting] = {}
        self._sent: dict[tuple[str, int | str], list[float]] = {}
        self._lock = threading.Lock()

    # --- what's saved about someone ---

    def address(self, user: int) -> str:
        return self._store.view(user).setting("email")

    def confirmed(self, user: int) -> bool:
        return bool(self.address(user) and self._store.view(user).setting("email_ok"))

    def everyone(self) -> bool:
        """That's how it is once boB can send email, unless an admin says otherwise."""
        return self._mail.on() and self._store.view(0).setting("codes") != "off"

    def asks(self, user: int) -> bool:
        return self.everyone() or self._store.view(user).setting("codes") == "on"

    def in_use(self) -> bool:
        return self.everyone() or any(self.asks(p["id"]) for p in self._accounts.people())

    def about(self, user: int) -> dict:
        """For someone's own Settings."""
        return {"address": self.address(user), "confirmed": self.confirmed(user), "codes": self.asks(user), "everyone": self.everyone(),
                "backups": len(self._backups(user)), "can": self._mail.on()}

    def _set_address(self, user: int, address: str, ok: bool) -> None:
        store = self._store.view(user)
        store.set_setting("email_ok", "")  # first, so an address is never taken for confirmed by mistake
        store.set_setting("email", address)
        store.set_setting("email_ok", "1" if ok else "")

    def _good(self, address: str, user: int) -> str:
        address = address.strip()
        if len(address) > 200 or not ADDRESS.fullmatch(address):
            raise Refused(400, "That doesn't look like an email address.")
        if self._taken(address, user):
            raise Refused(409, "Someone else here already uses that address.")
        return address

    def _taken(self, address: str, user: int = 0) -> bool:
        """By anyone but `user`."""
        return any(p["id"] != user and self.address(p["id"]).casefold() == address.casefold() for p in self._accounts.people())

    # --- signing in ---

    def begin(self, name: str, password: str, remember: bool, known: str, address: str) -> dict:
        """`known` is this browser's cookie from an earlier code, `address` where they connect from."""
        user = self._accounts.check(name, password, address, known)
        if not self.asks(user) or self._accounts.knows(known, user):
            return self._open(user, remember)
        waiting = _Waiting("sign_in", user, self.address(user), remember)
        ticket = self._wait(waiting)
        if not waiting.address:
            return {"next": "email", "ticket": ticket}
        return {"next": "code", "ticket": ticket, **self._send(waiting)}

    def first_address(self, ticket: str, address: str) -> dict:
        """Codes are needed, but this account has no address yet. Saved once the code proves it."""
        waiting = self._find(ticket, "sign_in")
        if self.address(waiting.user):
            raise Refused(409, "This account already has an email address. Sign in again.")
        waiting.address = self._good(address, waiting.user)
        return {"next": "code", "ticket": ticket, **self._send(waiting)}

    def again(self, ticket: str) -> dict:
        waiting = self._find(ticket, "sign_in")
        if not waiting.address:
            raise Refused(400, "Type your email address first.")
        return self._send(waiting)

    def finish(self, ticket: str, code: str, known: str) -> dict:
        waiting = self._check(ticket, "sign_in", code, backups=True)
        return self._open(waiting.user, waiting.remember, self._accounts.know(known, waiting.user) if waiting.remember else "")

    def _open(self, user: int, remember: bool, known: str = "") -> dict:
        return {"token": self._accounts.start(user, remember), "known": known, "remember": remember}

    # --- making your own account ---

    def open_door(self) -> bool:
        """May anyone sign up?"""
        return self._mail.on() and self._store.view(0).setting("sign_up") == "on"

    def set_door(self, who: Who, on: bool) -> None:
        self._admins_only(who)
        if on and not self._mail.on():
            raise Refused(409, "Set up email first, under Connections: new people get a code to prove their address.")
        self._store.view(0).set_setting("sign_up", "on" if on else "")

    def sign_up(self, name: str, address: str, password: str) -> dict:
        """There's no account until the code is typed."""
        if not self.open_door():
            raise Refused(403, "Ask whoever runs this server for an account.")
        name, address = self._accounts.may_join(name, password), address.strip()
        if len(address) > 200 or not ADDRESS.fullmatch(address):
            raise Refused(400, "That doesn't look like an email address.")
        if not self._count("sign_up", address.casefold(), _AN_HOUR["sign_up"]) or not self._count("sign_up", "", _NEWCOMERS):
            raise Refused(429, "That's a lot of codes. Try again in an hour.")
        waiting = _Waiting("sign_up", 0, address, True, name, self._accounts.hash(password))
        if not self._taken(address):  # if it is, only its owner may know
            waiting.code = _digits()
            self._post(address, letters.sign_up(self._name, waiting.code, _MINUTES))
        return {"next": "join", "ticket": self._wait(waiting), "to": _hidden(address), "problem": ""}

    def join(self, ticket: str, code: str, known: str) -> dict:
        if not self.open_door():
            raise Refused(403, "Ask whoever runs this server for an account.")
        waiting = self._check(ticket, "sign_up", code)
        self._good(waiting.address, 0)
        user = self._accounts.join(waiting.name, waiting.password)
        self._set_address(user, waiting.address, True)
        return {**self._open(user, True, self._accounts.know(known, user)), "joined": waiting.name}

    # --- forgot your password ---

    def forgot(self, who: str) -> dict:
        """`who` is a name or an address. Whoever asks can't tell from the answer whether it's anyone's."""
        if not self._mail.on():
            raise Refused(409, f"{self._name} can't send email yet. Ask whoever runs this server to reset your password.")
        who = who.strip()
        user = self._accounts.find(who) or next((p["id"] for p in self._accounts.people() if self.address(p["id"]).casefold() == who.casefold() != ""), 0)
        waiting = _Waiting("forgot", user if user and self.confirmed(user) else 0)
        if waiting.user and self._may_send(waiting):
            waiting.address, waiting.code = self.address(user), _digits()
            self._post(waiting.address, letters.forgot(self._name, self._person(user), waiting.code, _MINUTES))
        return {"ticket": self._wait(waiting)}

    def reset(self, ticket: str, code: str, password: str, known: str) -> dict:
        good_password(password)  # before the code is used up
        waiting = self._check(ticket, "forgot", code)
        if self.address(waiting.user) != waiting.address:
            raise Refused(409, "That account's email address was changed. Start again.")
        # A code to sign in would go to the same inbox, so there's no use in asking for that one too.
        self._accounts.set_password(waiting.user, password)
        self._drop(waiting.user)
        self.tell_changed(waiting.user, "password")
        return self._open(waiting.user, True, self._accounts.know(known, waiting.user))

    # --- your own settings ---

    def set_address(self, who: Who, address: str, password: str, came_from: str) -> dict:
        """Sends a code there. Nothing changes until it's typed."""
        self._accounts.confirm_password(who, password, came_from)
        waiting = _Waiting("confirm", who.user, self._good(address, who.user))
        if not self._mail.on():
            raise Refused(409, f"{self._name} can't send email yet. An admin sets that up under Connections.")
        ticket, sent = self._wait(waiting), self._send(waiting)
        if sent["problem"]:
            raise Refused(503, sent["problem"])
        return {"ticket": ticket}

    def confirm_address(self, who: Who, ticket: str, code: str) -> None:
        if self._find(ticket, "confirm").user != who.user:
            raise Wrong("That isn't the code.")
        old, was = self.address(who.user), self.confirmed(who.user)
        address = self._check(ticket, "confirm", code).address
        self._set_address(who.user, self._good(address, who.user), True)
        if was and old.casefold() != address.casefold():
            self._post(old, letters.changed(self._name, who.name, "email address"))

    def set_codes(self, who: Who, on: bool, password: str, came_from: str) -> dict:
        self._accounts.confirm_password(who, password, came_from)
        store = self._store.view(who.user)
        if on:
            if not self._mail.on() or not self.confirmed(who.user):
                raise Refused(409, "Confirm your email address first.")
            store.set_setting("codes", "on")
            return {"backups": self._new_backups(who.user)}
        if self.everyone():
            raise Refused(409, "An admin decided that everyone uses codes here.")
        store.set_setting("codes", "")
        store.set_setting("backups", "")
        return {}

    def new_backups(self, who: Who, password: str, came_from: str) -> dict:
        self._accounts.confirm_password(who, password, came_from)
        if not self.asks(who.user):
            raise Refused(409, "You only need those when codes are on.")
        return {"backups": self._new_backups(who.user)}

    def tell_changed(self, user: int, what: str) -> None:
        if self._mail.on() and self.confirmed(user):
            self._post(self.address(user), letters.changed(self._name, self._person(user), what))

    # --- for admins ---

    def set_everyone(self, who: Who, on: bool) -> None:
        self._admins_only(who)
        if on and not (self._mail.on() and self.confirmed(who.user)):
            raise Refused(409, "Confirm your own email address first, on the Main tab. Otherwise you could lock yourself out.")
        self._store.view(0).set_setting("codes", "on" if on else "off")

    def check_new_address(self, address: str) -> str:
        """For a new person. Needed once boB can send email."""
        return self._good(address, 0) if address.strip() or self._mail.on() else ""

    def set_their_address(self, who: Who, user: int, address: str) -> None:
        """Not confirmed: the first right code from there does that."""
        self._admins_only(who)
        if user == who.user:
            raise Refused(409, "Change your own on the Main tab.")
        if not any(p["id"] == user for p in self._accounts.people()):
            raise Refused(404, "That person is already gone.")
        address = self._good(address, user)
        if address.casefold() == self.address(user).casefold():
            return
        old = self.address(user) if self.confirmed(user) else ""
        self._set_address(user, address, False)
        if old and self._mail.on():
            self._post(old, letters.changed(self._name, self._person(user), "email address"))

    def turn_off(self) -> None:
        """For everyone, from the server itself: when email is broken and nobody can get in."""
        self._store.view(0).set_setting("codes", "off")
        for person in self._accounts.people():
            self._store.view(person["id"]).set_setting("codes", "")

    @staticmethod
    def _admins_only(who: Who) -> None:
        if not who.admin:
            raise Refused(403, "Only an admin can do that.")

    # --- codes ---

    def _person(self, user: int) -> str:
        return next((p["name"] for p in self._accounts.people() if p["id"] == user), "")

    def _wait(self, waiting: _Waiting) -> str:
        ticket, now = secrets.token_urlsafe(24), time.monotonic()
        with self._lock:
            for old in [t for t, w in self._waiting.items() if w.until < now]:
                del self._waiting[old]
            # Anyone can ask for a forgotten password, so those can't push out people who are signing in.
            same = [t for t, w in self._waiting.items() if w.why == waiting.why]
            if len(same) >= _MOST_WAITING:
                del self._waiting[same[0]]
            self._waiting[ticket] = waiting
        return ticket

    def _drop(self, user: int) -> None:
        with self._lock:
            for ticket in [t for t, w in self._waiting.items() if w.user == user]:
                del self._waiting[ticket]

    def _find(self, ticket: str, why: str) -> _Waiting:
        waiting = self._waiting.get(ticket)
        if waiting is None or waiting.why != why or waiting.until < time.monotonic():
            raise Refused(409, "That took too long. Start again.")
        return waiting

    def _check(self, ticket: str, why: str, typed: str, backups: bool = False) -> _Waiting:
        """The one this code belongs to. Each try counts before it's checked, and a right one is used up."""
        with self._lock:
            waiting = self._find(ticket, why)
            waiting.tries += 1
            if waiting.tries > _TRIES:
                del self._waiting[ticket]
                raise Refused(409, "Too many tries. Start again.")
            digits = re.sub(r"[\s-]", "", typed)
            right = bool(waiting.code) and hmac.compare_digest(digits.encode(), waiting.code.encode())
            backup = not right and backups and self._use_backup(waiting.user, typed)
            if not right and not backup:
                raise Wrong("That isn't the code.")
            del self._waiting[ticket]
        if right and waiting.why == "sign_in" and not self.confirmed(waiting.user):
            now = self.address(waiting.user)
            if not now or now == waiting.address:  # unless an admin changed it meanwhile
                self._set_address(waiting.user, self._good(waiting.address, waiting.user), True)
        return waiting

    def _may_send(self, waiting: _Waiting) -> bool:
        return self._count(waiting.why, waiting.user, _AN_HOUR[waiting.why])

    def _count(self, why: str, whose: int | str, most: int) -> bool:
        key, now = (why, whose), time.monotonic()
        with self._lock:
            sent = [t for t in self._sent.get(key, []) if now - t < 3600]
            ok = len(sent) < most
            self._sent[key] = [*sent, now] if ok else sent
        return ok

    def _send(self, waiting: _Waiting) -> dict:
        """Sends a new code. If that doesn't work, it says why: someone signing in can still use a backup code."""
        shown = {"to": _hidden(waiting.address)}
        if not self._may_send(waiting):
            return {**shown, "problem": "That's a lot of codes. Use the last one, or try again in an hour."}
        code = _digits()
        make = letters.sign_in if waiting.why == "sign_in" else letters.confirm
        try:
            self._mail.send(waiting.address, make(self._name, self._person(waiting.user), code, _MINUTES))
        except MailError as exc:
            log.warning("could not send a code: %s", exc)
            return {**shown, "problem": "I couldn't send that email. Try again in a moment." + (" Or use a backup code." if waiting.why == "sign_in" else "")}
        with self._lock:
            waiting.code, waiting.tries, waiting.until = code, 0, time.monotonic() + _MINUTES * 60
        return {**shown, "problem": ""}

    def _post(self, address: str, letter: letters.Letter) -> None:
        """Send it without waiting: how long that takes would tell that the account exists."""
        def work() -> None:
            try:
                self._mail.send(address, letter)
            except MailError as exc:
                log.warning("could not send an email: %s", exc)
        threading.Thread(target=work, daemon=True).start()

    # --- backup codes: for when email doesn't work ---

    def _backups(self, user: int) -> list[str]:
        return json.loads(self._store.view(user).setting("backups") or "[]")

    def _new_backups(self, user: int) -> list[str]:
        made = ["-".join("".join(secrets.choice(_LETTERS) for _ in range(4)) for _ in range(3)) for _ in range(_BACKUPS)]
        self._store.view(user).set_setting("backups", json.dumps([_backup_hash(code) for code in made]))
        return made

    def _use_backup(self, user: int, typed: str) -> bool:
        saved, got = self._backups(user), _backup_hash(typed)
        if got not in saved:
            return False
        self._store.view(user).set_setting("backups", json.dumps([h for h in saved if h != got]))
        return True


def _digits() -> str:
    return f"{secrets.randbelow(10 ** 6):06d}"


def _backup_hash(code: str) -> str:
    return hashlib.sha256(re.sub(r"[^A-Z0-9]", "", code.upper()).encode()).hexdigest()


def _hidden(address: str) -> str:
    """Enough to know which inbox to look in."""
    name, _, place = address.partition("@")
    return f"{name[:1]}•••@{place}"
