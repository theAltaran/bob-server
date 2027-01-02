"""The web server: standard library only, live updates over Server-Sent Events.

People sign in and get a cookie. Devices send a key ("Authorization: Bearer bob_...") and may only use /api/v1/;
cookies don't work there, and keys don't work anywhere else. Other websites can't act through a visitor's
browser: POSTs must be JSON or raw sound (which browsers won't send across sites without permission), and
requests must be addressed to a local name, an IP address or one of our own domains.
"""

import asyncio
import base64
import hashlib
import ipaddress
import json
import logging
import re
import secrets
import struct
import time
from html import escape
from pathlib import Path

from buddy import VERSION, VERSION_NAME
from buddy.accounts import KEY_PERMISSIONS, PERMISSIONS, REMEMBER, Refused, Who, Wrong
from buddy.box import Box
from buddy.ears import MAX_SECONDS, RATE
from buddy.fleet import BRIGHT, IDLE
from buddy.guard import visitor

log = logging.getLogger("buddy.web")

_PAGE = Path(__file__).with_name("page.html")
_MAX_BODY = 16 * 1024
_MAX_SOUND = MAX_SECONDS * RATE * 2
_MAX_TEXT = 2000
_MAX_CLIENTS = 60
_MAX_CLIENTS_EACH = 16
_MAX_LISTENERS = 8
_SCRIPTS = {f"/{name}": Path(__file__).with_name(name) for name in ("mic.js", "show.js", "settings.js")}
_LOGIN = Path(__file__).with_name("login.html")
_API = "/api/v1/"
_PUBLIC = {("GET", "/"), ("POST", "/setup"), *(("POST", "/login" + step) for step in ("", "/email", "/again", "/code", "/forgot", "/reset", "/new", "/join"))}  # everything else needs a cookie or a key
_FOR_DEVICES = {"msg", "busy", "face", "scene", "ringing", "timers"}  # devices aren't sent the memory, lists or thoughts
_READ_TIMEOUT = 20.0
_WRITE_TIMEOUT = 20.0
_PING_INTERVAL = 15.0
_ANSWER_TIMEOUT = 240.0

_REASONS = {200: "OK", 400: "Bad Request", 401: "Unauthorized", 403: "Forbidden", 404: "Not Found", 409: "Conflict", 413: "Content Too Large",
            415: "Unsupported Media Type", 429: "Too Many Requests", 503: "Service Unavailable", 504: "Gateway Timeout"}


class _HttpError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


class Web:
    """`hub` is the app: see Hub in app.py."""

    def __init__(self, hub, *, name: str, domains: tuple[str, ...] = ()) -> None:
        self._hub, self._name = hub, name
        self._listeners = 0
        self._domains = domains  # your own domains, when boB is behind a proxy
        self._clients: dict[asyncio.Queue, Who] = {}

    def broadcast(self, user: int, event: str, data) -> None:
        """To every open page and device of one person."""
        for queue, who in list(self._clients.items()):
            if who.user != user:
                continue
            try:
                queue.put_nowait((event, data))
            except asyncio.QueueFull:
                # A stalled browser: drop it. EventSource reconnects and gets a full snapshot.
                self._clients.pop(queue, None)

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            try:
                method, path, headers = await asyncio.wait_for(self._head(reader), _READ_TIMEOUT)
                if not _is_ours(headers.get("host", ""), self._domains):
                    raise _HttpError(403, "open this page by its local name or IP address")
                who = self._who(path, headers)
                if who is None and (method, path) not in _PUBLIC:
                    raise _HttpError(401, "bad or missing key" if path.startswith(_API) else "sign in first")
                if method == "GET" and path in ("/wake", _API + "wake"):
                    await self._wake(who, headers, reader, writer)
                elif (method, path) == ("GET", _API + "box"):
                    await self._box(who, headers, reader, writer)
                else:
                    body = await asyncio.wait_for(self._body(reader, path, headers), _READ_TIMEOUT)
                    await self._route(who, method, path, headers, body, writer)
            except (_HttpError, Refused) as exc:
                await self._json(writer, exc.status, {"error": exc.message})
        except (OSError, TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            pass  # client went away, or never sent a whole request
        except Exception:
            log.exception("web: request failed")
        finally:
            writer.close()

    def _who(self, path: str, headers: dict[str, str]) -> Who | None:
        if path.startswith(_API):
            kind, _, key = headers.get("authorization", "").partition(" ")
            return self._hub.accounts.by_key(key.strip()) if kind.lower() == "bearer" else None
        found = (self._hub.accounts.by_session(token) for _, token in _cookies(headers))
        return next(filter(None, found), None)

    async def _head(self, reader):
        head = (await reader.readuntil(b"\r\n\r\n")).decode("latin-1")
        request, *lines = head.split("\r\n")
        parts = request.split(" ")
        if len(parts) != 3:
            raise _HttpError(400, "bad request")
        headers = {}
        for line in lines:
            name, sep, value = line.partition(":")
            if sep:
                headers[name.strip().lower()] = value.strip()
        return parts[0], parts[1].split("?", 1)[0], headers

    async def _body(self, reader, path, headers) -> bytes:
        length = headers.get("content-length", "0")
        if not (length.isascii() and length.isdigit()):
            raise _HttpError(400, "bad content length")
        if int(length) > (_MAX_SOUND if path in ("/listen", _API + "listen") else _MAX_BODY):
            raise _HttpError(413, "message too long")
        return await reader.readexactly(int(length)) if int(length) else b""

    async def _route(self, who, method, path, headers, body, writer) -> None:
        if (method, path) == ("GET", "/"):
            return await self._page(who, headers, writer)
        api = path.startswith(_API)
        if api:
            path = "/" + path[len(_API):]
        spoken = re.fullmatch(r"/voice/(\d{1,15})/(\d{1,4})", path, re.ASCII)
        if spoken and method == "GET":
            got = await self._hub.speak(who, int(spoken[1]), int(spoken[2]))
            if got is None:
                raise _HttpError(404, "nothing to say")
            return await self._respond(writer, 200, "audio/wav", got[0], {"X-Parts": str(got[1])})
        if (method, path) == ("POST", "/listen"):
            return await self._listen(headers, body, writer)
        if (method, path) == ("GET", "/events"):
            return await self._events(who, writer)
        if (method, path) == ("POST", "/send"):
            self._send(who, self._parse(headers, body))
            return await self._json(writer, 200, {"ok": True})
        if (method, path) == ("POST", "/quiet"):
            self._parse(headers, body)
            self._hub.buddy(who.user).quiet()
            self._hub.buddy(who.user).brain.drop()
            return await self._json(writer, 200, {"ok": True})
        if api:
            if (method, path) == ("GET", "/me"):
                return await self._json(writer, 200, {"version": VERSION, "name": who.name, "device": who.device, "permissions": sorted(who.permissions),
                                                      **self._hub.abilities()})
            if (method, path) == ("POST", "/ask"):
                answer = self._send(who, self._parse(headers, body))
                try:
                    async with asyncio.timeout(_ANSWER_TIMEOUT):
                        return await self._json(writer, 200, await answer)
                except TimeoutError:
                    raise _HttpError(504, "that took too long") from None
            raise _HttpError(404, "not found")
        if method == "GET" and path in _SCRIPTS:
            return await self._respond(writer, 200, "text/javascript", _SCRIPTS[path].read_bytes())
        if (method, path) == ("GET", "/upcoming"):
            return await self._json(writer, 200, self._hub.upcoming(who))
        if (method, path) == ("GET", "/account"):
            return await self._json(writer, 200, self._account(who))
        tried = re.fullmatch(r"/voices/([\w-]{1,80})/([\d.]{1,5})", path, re.ASCII)
        if tried and method == "GET":
            sound = await self._hub.try_voice(tried[1], tried[2])
            if sound is None:
                raise _HttpError(404, "no such voice")
            return await self._respond(writer, 200, "audio/wav", sound)
        if method != "POST":
            raise _HttpError(404, "not found")
        await self._post(who, path, headers, self._parse(headers, body), writer)

    async def _post(self, who: Who | None, path: str, headers, data: dict, writer) -> None:
        """What only people, in a browser, can do."""
        accounts, hub = self._hub.accounts, self._hub
        address = visitor(str((writer.get_extra_info("peername") or ("?",))[0]), headers.get("x-real-ip", ""))
        # Password checks are slow on purpose, so they run beside the event loop.
        if path == "/setup":
            token = await self._guarded(address, accounts.setup, _text(data, "code"), _text(data, "name"), _text(data, "password"), address)
            return await self._json(writer, 200, {"ok": True}, _cookie(headers, token, True))
        if path.startswith("/login"):
            return await self._login(path, headers, data, address, writer)
        extra, reply = None, {"ok": True}
        if path == "/delete":
            self._delete(who, data)
        elif path == "/logout":
            if data.get("others") is True:
                accounts.sign_out_others(who)
            else:
                accounts.sign_out(who)
                extra = _cookie(headers, "", False, gone=True)
            hub.changed(who.user)
        elif path == "/account/password":
            await asyncio.to_thread(accounts.change_password, who, _text(data, "old"), _text(data, "new"), address)
            hub.signin.tell_changed(who.user, "password")
            hub.changed(who.user)
        elif path == "/account/email":
            reply |= await asyncio.to_thread(hub.signin.set_address, who, _text(data, "email"), _text(data, "password"), address)
        elif path == "/account/email/confirm":
            await asyncio.to_thread(hub.signin.confirm_address, who, _text(data, "ticket"), _text(data, "code"))
            self.broadcast(who.user, "email", {})
        elif path == "/account/codes":
            reply |= await asyncio.to_thread(hub.signin.set_codes, who, data.get("on") is True, _text(data, "password"), address)
        elif path == "/account/backups":
            reply |= await asyncio.to_thread(hub.signin.new_backups, who, _text(data, "password"), address)
        elif path == "/account/timezone":
            hub.set_timezone(who, _text(data, "zone"), data.get("only_if_unset") is True)
        elif path == "/account/voice":
            hub.set_voice(who, _text(data, "voice"), _text(data, "speed"))
        elif path == "/account/personality":
            hub.set_personality(who, data)
        elif path == "/account/home":
            await asyncio.to_thread(hub.set_home, who, _text(data, "url"), _text(data, "token"), _text(data, "protect"))
            hub.use_home(who.user)
        elif path == "/account/home/delete":
            hub.forget_home(who)
            hub.use_home(who.user)
        elif path == "/account/ai":
            if who.admin:
                raise _HttpError(400, "You're an admin: pick the default for everyone, under AI.")
            hub.choose_ai(who, _text(data, "provider"))
        elif path == "/account/weather":
            await asyncio.to_thread(hub.set_weather, who, _text(data, "zip"), data.get("on") is True, _text(data, "key"))
        elif path == "/account/weather/key/delete":
            if not who.admin:
                raise _HttpError(403, "Only an admin can do that.")
            hub.weather.forget_key()
        elif path == "/account/keys":
            reply["key"] = accounts.add_key(who, _text(data, "name"), data.get("permissions", []))
        elif path == "/account/keys/rename":
            hub.rename_box(who, _id(data), _text(data, "name"))
        elif path == "/account/keys/delete":
            accounts.delete_key(who, _id(data))
            hub.changed(who.user)
        elif path in ("/ai", "/ai/models", "/ai/key", "/ai/key/delete"):
            if not who.admin:
                raise _HttpError(403, "Only an admin can do that.")
            if path == "/ai/key/delete":
                hub.mind.forget_key()
            elif path == "/ai/key":
                await asyncio.to_thread(hub.mind.save_key, _text(data, "key"))
            elif path == "/ai":
                await asyncio.to_thread(hub.mind.save, _text(data, "provider"), _text(data, "url"), _text(data, "model"), data.get("active") is True)
            else:
                reply["models"] = await asyncio.to_thread(hub.mind.models, _text(data, "provider"), _text(data, "url"))
        elif path.startswith("/links/"):
            if not who.admin:
                raise _HttpError(403, "Only an admin can do that.")
            if path == "/links/seerr":
                await asyncio.to_thread(hub.seerr.save, _text(data, "url"), _text(data, "email"), _text(data, "password"), _text(data, "library"))
            elif path == "/links/seerr/delete":
                hub.seerr.forget()
            elif path == "/links/mail":
                await asyncio.to_thread(hub.mail.save, *(_text(data, k) for k in ("host", "port", "user", "password", "sender")))
            elif path == "/links/mail/delete":
                if hub.signin.in_use():
                    raise _HttpError(409, "People sign in with codes from their email. Switch that off first.")
                hub.mail.forget()
            elif path == "/links/mail/test":
                await asyncio.to_thread(hub.mail.test, _text(data, "to"))
            else:
                raise _HttpError(404, "not found")
        elif path == "/boxes/send":
            await hub.send_update(who, None if data.get("all") is True else _id(data), data.get("now") is True)
        elif path == "/boxes/light":
            await hub.set_light(who, _id(data), _text(data, "idle"), data.get("bright") if type(data.get("bright")) is int else 0,
                                data["moon"] if type(data.get("moon")) is bool else None)
        elif path == "/boxes/volume":
            await hub.set_volume(who, _id(data), data["percent"] if type(data.get("percent")) is int else -1)
        elif path == "/boxes/sleep":
            await hub.sleep_box(who, _id(data))
        elif path == "/people":
            email = hub.signin.check_new_address(_text(data, "email") if "email" in data else "")
            person = await asyncio.to_thread(accounts.add_person, who, _text(data, "name"), _text(data, "password"), data.get("permissions", []))
            if email:
                hub.signin.set_their_address(who, person, email)
        elif path == "/people/email":
            hub.signin.set_their_address(who, _id(data), _text(data, "email"))
        elif path == "/people/codes":
            hub.signin.set_everyone(who, data.get("on") is True)
        elif path == "/people/door":
            hub.signin.set_door(who, data.get("on") is True)
        elif path == "/people/unblock":
            if not who.admin:
                raise _HttpError(403, "Only an admin can do that.")
            hub.guard.forgive(_text(data, "address"))
        elif path == "/people/change":
            person = _id(data)
            await asyncio.to_thread(lambda: accounts.change_person(who, person, permissions=data.get("permissions"),
                                                                   admin=data.get("admin"), password=data.get("password")))
            if data.get("admin") is True:
                hub.now_admin(person)
            hub.changed(person)
        elif path == "/people/delete":
            accounts.delete_person(who, _id(data))
            hub.forget(_id(data))
        else:
            raise _HttpError(404, "not found")
        await self._json(writer, 200, reply, extra)

    async def _guarded(self, address: str, step, *data):
        guard = self._hub.guard
        guard.check(address)
        try:
            return await asyncio.to_thread(step, *data)
        except Wrong:
            guard.wrong(address)
            raise

    async def _login(self, path: str, headers, data: dict, address: str, writer) -> None:
        """Getting in, one step at a time: see signin.py."""
        signin = self._hub.signin
        known = next((v for _, v in _cookies(headers, _KNOWN)), "")
        step, wanted = {
            "/login": (signin.begin, lambda: (_text(data, "name"), _text(data, "password"), data.get("remember") is True, known, address)),
            "/login/email": (signin.first_address, lambda: (_text(data, "ticket"), _text(data, "email"))),
            "/login/again": (signin.again, lambda: (_text(data, "ticket"),)),
            "/login/code": (signin.finish, lambda: (_text(data, "ticket"), _text(data, "code"), known)),
            "/login/forgot": (signin.forgot, lambda: (_text(data, "who"),)),
            "/login/reset": (signin.reset, lambda: (_text(data, "ticket"), _text(data, "code"), _text(data, "password"), known)),
            "/login/new": (signin.sign_up, lambda: (_text(data, "name"), _text(data, "email"), _text(data, "password"))),
            "/login/join": (signin.join, lambda: (_text(data, "ticket"), _text(data, "code"), known)),
        }[path]
        got = await self._guarded(address, step, *wanted())
        token, seen = got.pop("token", ""), got.pop("known", "")
        if "joined" in got:
            self._hub.tell_admins(f"{got.pop('joined')} just made an account. The Sign up button is still on: you can switch it off in Settings, under People.")
        cookies = _cookie(headers, token, got.get("remember", False)) if token else {}
        if seen:
            cookies["Set-Cookie"] = cookies["Set-Cookie"], _cookie(headers, seen, True, names=_KNOWN)["Set-Cookie"]
        await self._json(writer, 200, {"ok": True, **got}, cookies)

    def _account(self, who: Who) -> dict:
        accounts = self._hub.accounts
        return {"version": VERSION, "id": who.user, "name": who.name, "admin": who.admin, "permissions": sorted(who.permissions), "all": PERMISSIONS,
                "deviceAll": {k: v for k, v in KEY_PERMISSIONS.items() if who.can(k)}, "keys": accounts.keys(who), "versionName": VERSION_NAME, "screens": {"idle": IDLE, "bright": BRIGHT}, "boxes": [b for b in self._hub.boxes_known() if who.admin or b["user"] == who.user], "home": self._hub.home(who), **self._hub.likes(who),
                "email": self._hub.signin.about(who.user), "door": self._hub.signin.open_door(), "blocked": self._hub.guard.blocked() if who.admin else None, "people": self._hub.people() if who.admin else None, "ai": self._hub.ai(who), "movies": self._hub.seerr.on(), "links": self._hub.links(who)}

    async def _wake(self, who, headers, reader, writer) -> None:
        """A WebSocket: microphone sound comes in, "hey" and "stop" go out."""
        host = headers.get("host", "")
        if not who.device and headers.get("origin", "").partition("://")[2] != host:
            raise _HttpError(403, "not from this page")  # browsers let any website open a WebSocket, so check
        accept = _accept(headers)
        if self._listeners >= _MAX_LISTENERS:
            raise _HttpError(503, "too many microphones")
        listener = self._hub.wake.listener() if self._hub.wake else None
        if listener is None:
            raise _HttpError(404, "the wake word is switched off")
        self._listeners += 1
        self._hub.floor.microphones += 1
        try:
            await self._write(writer, accept)
            checked = time.monotonic()
            while True:
                if time.monotonic() - checked > _PING_INTERVAL:
                    checked = time.monotonic()
                    if self._hub.accounts.fresh(who) is None:
                        return await self._write(writer, b"\x88\x00")
                async with asyncio.timeout(30):  # an open microphone never goes quiet this long
                    kind, data = await _frame(reader)
                if kind == 8:
                    return await self._write(writer, b"\x88\x00")
                if kind == 9:
                    await self._write(writer, bytes([0x8A, len(data)]) + data)
                if kind != 2 or len(data) % 2:
                    continue
                for word in await asyncio.to_thread(listener.feed, data):
                    if word == "hey" and not await self._hub.floor.claim(listener, False, 0):
                        continue  # a box is answering, or another page
                    await self._write(writer, bytes([0x81, len(word)]) + word.encode())
        finally:
            self._listeners -= 1
            self._hub.floor.microphones -= 1

    async def _box(self, who, headers, reader, writer) -> None:
        """The desk box's one connection: everything goes over this WebSocket. See box.py."""
        accept = _accept(headers)
        queue = self._join(who)

        async def send(kind: int, data: bytes) -> None:
            size = bytes([len(data)]) if len(data) < 126 else b"\x7e" + struct.pack(">H", len(data))
            await self._write(writer, bytes([128 | kind]) + size + data)

        try:
            await self._write(writer, accept)
            await Box(self._hub, who, send).run(lambda: _frame(reader), queue)
        finally:
            self._clients.pop(queue, None)

    async def _listen(self, headers, body, writer) -> None:
        # Like JSON, this type can't be sent from another website without permission.
        if headers.get("content-type", "") != "application/octet-stream":
            raise _HttpError(415, "sound samples only")
        if not body or len(body) % 2:
            raise _HttpError(400, "bad recording")
        heard = await self._hub.listen(body)
        if heard is None:
            raise _HttpError(404, "listening is switched off")
        await self._json(writer, 200, {"text": heard[0][:_MAX_TEXT], "unsure": not heard[1]})

    @staticmethod
    def _parse(headers, body) -> dict:
        if headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            raise _HttpError(415, "JSON only")
        try:
            data = json.loads(body)
        except ValueError:
            raise _HttpError(400, "bad JSON") from None
        if not isinstance(data, dict):
            raise _HttpError(400, "bad JSON")
        return data

    def _send(self, who, data) -> asyncio.Future:
        """Pass a message on. The result is the answer, once there is one."""
        text = data.get("text")
        if not isinstance(text, str) or not text.strip():
            raise _HttpError(400, "empty message")
        if len(text) > _MAX_TEXT:
            raise _HttpError(413, "message too long")
        answer = self._hub.receive(who, text.strip(), data.get("unsure") is True)
        if answer is None:
            raise _HttpError(503, "Slow down a little, I'm still thinking.")
        return answer

    def _delete(self, who, data) -> None:
        table, row_id = data.get("table"), data.get("id")
        if table not in ("facts", "reminders", "items") or type(row_id) is not int:
            raise _HttpError(400, "nothing to delete")
        self._hub.buddy(who.user).delete(table, row_id)

    def _join(self, who) -> asyncio.Queue:
        """Start collecting live updates for one page or device."""
        if len(self._clients) >= _MAX_CLIENTS or sum(w.user == who.user for w in self._clients.values()) >= _MAX_CLIENTS_EACH:
            raise _HttpError(503, "too many open pages")
        queue: asyncio.Queue = asyncio.Queue(maxsize=100)
        self._clients[queue] = who
        return queue

    async def _events(self, who, writer) -> None:
        queue = self._join(who)
        try:
            await self._write(writer, b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n"
                                      b"Cache-Control: no-store\r\nX-Accel-Buffering: no\r\nConnection: close\r\n\r\nretry: 2000\n\n")
            await self._write(writer, self._sse("hello", self._hub.snapshot(who)))
            while queue in self._clients:
                try:
                    event, data = await asyncio.wait_for(queue.get(), _PING_INTERVAL)
                except TimeoutError:
                    event = data = None
                if self._hub.accounts.fresh(who) is None:
                    return  # signed out, or the key was removed
                if event is None:
                    await self._write(writer, b": ping\n\n")
                elif not who.device or event in _FOR_DEVICES:
                    await self._write(writer, self._sse(event, data))
        finally:
            self._clients.pop(queue, None)

    @staticmethod
    def _sse(event: str, data) -> bytes:
        return f"event: {event}\ndata: {json.dumps(data)}\n\n".encode()

    @staticmethod
    async def _write(writer, data: bytes) -> None:
        writer.write(data)
        async with asyncio.timeout(_WRITE_TIMEOUT):
            await writer.drain()

    async def _page(self, who, headers, writer) -> None:
        nonce = secrets.token_urlsafe(16)
        html = (_LOGIN if who is None else _PAGE).read_text(encoding="utf-8")
        html = html.replace("__MODE__", "setup" if who is None and self._hub.accounts.empty() else "login")
        html = html.replace("__NONCE__", nonce).replace("__NAME__", escape(self._name))
        html = html.replace("__DOOR__", "open" if self._hub.signin.open_door() else "")
        csp = (f"default-src 'none'; script-src 'nonce-{nonce}' 'self'; style-src 'nonce-{nonce}'; img-src data:; "
               "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        extra = {"Content-Security-Policy": csp}
        if who and self._hub.accounts.remembered(who):  # start the 90 days again
            name, token = next(c for c in _cookies(headers) if self._hub.accounts.by_session(c[1]))
            extra["Set-Cookie"] = _set_cookie(name, token, REMEMBER)
        await self._respond(writer, 200, "text/html; charset=utf-8", html.encode(), extra)

    async def _json(self, writer, status: int, data, extra=None) -> None:
        await self._respond(writer, status, "application/json", json.dumps(data).encode(), extra)

    async def _respond(self, writer, status, ctype, body: bytes, extra=None) -> None:
        headers = {"Content-Type": ctype, "Content-Length": str(len(body)), "Cache-Control": "no-store",
                   "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
                   "Connection": "close", **(extra or {})}
        head = f"HTTP/1.1 {status} {_REASONS[status]}\r\n" + "".join(f"{k}: {v}\r\n" for k, each in headers.items() for v in (each if isinstance(each, tuple) else (each,)))
        await self._write(writer, head.encode("latin-1") + b"\r\n" + body)


#: The first is for https. Browsers never send it over plain http, nor let another subdomain set it.
_COOKIES = ("__Host-bob", "bob_session")
_KNOWN = ("__Host-bob-known", "bob_known")  # this browser has shown a code before


def _cookies(headers: dict[str, str], names: tuple[str, str] = _COOKIES) -> list[tuple[str, str]]:
    pairs = [part.strip().partition("=") for part in headers.get("cookie", "").split(";")]
    return [(name, value) for wanted in names for name, _, value in pairs if name == wanted and value]


def _set_cookie(name: str, token: str, age: int | None) -> str:
    return (f"{name}={token}; Path=/; HttpOnly; SameSite=Lax" + ("; Secure" if name.startswith("__Host-") else "")
            + ("" if age is None else f"; Max-Age={age}"))


def _cookie(headers: dict[str, str], token: str, remember: bool, gone: bool = False, names: tuple[str, str] = _COOKIES) -> dict:
    name = names[0 if headers.get("origin", "").startswith("https://") else 1]
    return {"Set-Cookie": _set_cookie(name, token, 0 if gone else REMEMBER if remember else None)}


def _text(data: dict, key: str) -> str:
    if not isinstance(data.get(key), str):
        raise _HttpError(400, f"{key} is missing")
    return data[key]


def _id(data: dict) -> int:
    if type(data.get("id")) is not int:
        raise _HttpError(400, "id is missing")
    return data["id"]


def _accept(headers: dict[str, str]) -> bytes:
    """The answer that turns a request into a WebSocket."""
    key = headers.get("sec-websocket-key", "")
    if headers.get("upgrade", "").lower() != "websocket" or not key:
        raise _HttpError(400, "WebSocket only")
    accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
    return ("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept}\r\n\r\n").encode()


async def _frame(reader) -> tuple[int, bytes]:
    """One WebSocket message from a browser or a box."""
    first, second = await reader.readexactly(2)
    size = second & 127
    if size == 126:
        size = struct.unpack(">H", await reader.readexactly(2))[0]
    if not first & 128 or not second & 128 or size > 16384 or (first & 8 and size > 125):
        raise OSError("bad WebSocket frame")
    mask = await reader.readexactly(4)
    data = await reader.readexactly(size)
    mask = int.from_bytes((mask * (size // 4 + 1))[:size], "big")
    return first & 15, (int.from_bytes(data, "big") ^ mask).to_bytes(size, "big")


def _is_ours(host: str, domains: tuple[str, ...] = ()) -> bool:
    """True for an IP address, a bare name, a .local name, or one of `domains` or its subdomains."""
    name = host.rsplit(":", 1)[0] if re.search(r":\d+$", host) else host
    try:
        ipaddress.ip_address(name.strip("[]"))
        return True
    except ValueError:
        name = name.lower().rstrip(".")
        return bool(name) and ("." not in name or name.endswith((".local", ".lan", ".home.arpa"))
                              or any(name == d or name.endswith("." + d) for d in domains))
