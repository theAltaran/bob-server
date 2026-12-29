"""The chat page's web server: standard library only, live updates over Server-Sent Events.

Anyone on the home network can use it, by design: there is no login. Other websites can't reach
it through a visitor's browser, though: POSTs must be JSON (which browsers won't send across
sites without permission) and requests must be addressed to a local name, an IP address or one of our own domains.
Don't port-forward it.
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
from collections.abc import Awaitable, Callable
from html import escape
from pathlib import Path

from buddy.ears import MAX_SECONDS, RATE

log = logging.getLogger("buddy.web")

_PAGE = Path(__file__).with_name("page.html")
_MAX_BODY = 16 * 1024
_MAX_SOUND = MAX_SECONDS * RATE * 2
_MAX_TEXT = 2000
_MAX_CLIENTS = 24
_MAX_LISTENERS = 8
_SCRIPTS = {f"/{name}": Path(__file__).with_name(name) for name in ("mic.js", "show.js")}
_READ_TIMEOUT = 20.0
_WRITE_TIMEOUT = 20.0
_PING_INTERVAL = 15.0

_REASONS = {200: "OK", 400: "Bad Request", 403: "Forbidden", 404: "Not Found", 413: "Content Too Large",
            415: "Unsupported Media Type", 503: "Service Unavailable"}


class _HttpError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


class Web:
    def __init__(self, *, name: str, snapshot: Callable[[], dict],
                 on_message: Callable[[str, bool], bool], on_delete: Callable[[str, int], None],
                 on_voice: Callable[[int, int], Awaitable[tuple[bytes, int] | None]],
                 on_listen: Callable[[bytes], Awaitable[tuple[str, bool] | None]],
                 on_wake: Callable[[], "object | None"] = lambda: None, domains: tuple[str, ...] = ()) -> None:
        self._name = name
        self._snapshot, self._on_message, self._on_delete = snapshot, on_message, on_delete
        self._on_voice, self._on_listen, self._on_wake = on_voice, on_listen, on_wake
        self._listeners = 0
        self._domains = domains  # your own domains, when boB is behind a proxy
        self._clients: set[asyncio.Queue] = set()

    def broadcast(self, event: str, data) -> None:
        for queue in list(self._clients):
            try:
                queue.put_nowait((event, data))
            except asyncio.QueueFull:
                # A stalled browser: drop it. EventSource reconnects and gets a full snapshot.
                self._clients.discard(queue)

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            try:
                method, path, headers, body = await asyncio.wait_for(self._read(reader), _READ_TIMEOUT)
                if (method, path) == ("GET", "/wake"):
                    await self._wake(headers, reader, writer)
                else:
                    await self._route(method, path, headers, body, writer)
            except _HttpError as exc:
                await self._json(writer, exc.status, {"error": exc.message})
        except (OSError, TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            pass  # client went away, or never sent a whole request
        except Exception:
            log.exception("web: request failed")
        finally:
            writer.close()

    async def _read(self, reader):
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
        length = headers.get("content-length", "0")
        if not (length.isascii() and length.isdigit()):
            raise _HttpError(400, "bad content length")
        if int(length) > (_MAX_SOUND if parts[1] == "/listen" else _MAX_BODY):
            raise _HttpError(413, "message too long")
        body = await reader.readexactly(int(length)) if int(length) else b""
        return parts[0], parts[1].split("?", 1)[0], headers, body

    async def _route(self, method, path, headers, body, writer) -> None:
        if not _is_ours(headers.get("host", ""), self._domains):
            raise _HttpError(403, "open this page by its local name or IP address")
        if (method, path) == ("GET", "/"):
            return await self._page(writer)
        spoken = re.fullmatch(r"/voice/(\d{1,15})/(\d{1,4})", path, re.ASCII)
        if spoken and method == "GET":
            got = await self._on_voice(int(spoken[1]), int(spoken[2]))
            if got is None:
                raise _HttpError(404, "nothing to say")
            return await self._respond(writer, 200, "audio/wav", got[0], {"X-Parts": str(got[1])})
        if method == "GET" and path in _SCRIPTS:
            return await self._respond(writer, 200, "text/javascript", _SCRIPTS[path].read_bytes())
        if (method, path) == ("POST", "/listen"):
            return await self._listen(headers, body, writer)
        if (method, path) not in {("GET", "/events"), ("POST", "/send"), ("POST", "/delete")}:
            raise _HttpError(404, "not found")
        if path == "/events":
            return await self._events(writer)
        data = self._parse(headers, body)
        if path == "/send":
            self._send(data)
        else:
            self._delete(data)
        await self._json(writer, 200, {"ok": True})

    async def _wake(self, headers, reader, writer) -> None:
        """A WebSocket: microphone sound comes in, "hey" and "stop" go out."""
        host = headers.get("host", "")
        if not _is_ours(host, self._domains) or headers.get("origin", "").partition("://")[2] != host:
            raise _HttpError(403, "not from this page")  # browsers let any website open a WebSocket, so check
        key = headers.get("sec-websocket-key", "")
        if headers.get("upgrade", "").lower() != "websocket" or not key:
            raise _HttpError(400, "WebSocket only")
        if self._listeners >= _MAX_LISTENERS:
            raise _HttpError(503, "too many microphones")
        listener = self._on_wake()
        if listener is None:
            raise _HttpError(404, "the wake word is switched off")
        self._listeners += 1
        try:
            accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
            await self._write(writer, ("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                                       f"Sec-WebSocket-Accept: {accept}\r\n\r\n").encode())
            while True:
                async with asyncio.timeout(30):  # an open microphone never goes quiet this long
                    kind, data = await _frame(reader)
                if kind == 8:
                    return await self._write(writer, b"\x88\x00")
                if kind == 9:
                    await self._write(writer, bytes([0x8A, len(data)]) + data)
                if kind != 2 or len(data) % 2:
                    continue
                for word in await asyncio.to_thread(listener.feed, data):
                    await self._write(writer, bytes([0x81, len(word)]) + word.encode())
        finally:
            self._listeners -= 1

    async def _listen(self, headers, body, writer) -> None:
        # Like JSON, this type can't be sent from another website without permission.
        if headers.get("content-type", "") != "application/octet-stream":
            raise _HttpError(415, "sound samples only")
        if not body or len(body) % 2:
            raise _HttpError(400, "bad recording")
        heard = await self._on_listen(body)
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

    def _send(self, data) -> None:
        text = data.get("text")
        if not isinstance(text, str) or not text.strip():
            raise _HttpError(400, "empty message")
        if len(text) > _MAX_TEXT:
            raise _HttpError(413, "message too long")
        if not self._on_message(text.strip(), data.get("unsure") is True):
            raise _HttpError(503, "Slow down a little, I'm still thinking.")

    def _delete(self, data) -> None:
        table, row_id = data.get("table"), data.get("id")
        if table not in ("facts", "reminders", "items") or type(row_id) is not int:
            raise _HttpError(400, "nothing to delete")
        self._on_delete(table, row_id)

    async def _events(self, writer) -> None:
        if len(self._clients) >= _MAX_CLIENTS:
            raise _HttpError(503, "too many open pages")
        queue: asyncio.Queue = asyncio.Queue(maxsize=100)
        self._clients.add(queue)
        try:
            await self._write(writer, b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n"
                                      b"Cache-Control: no-store\r\nX-Accel-Buffering: no\r\nConnection: close\r\n\r\nretry: 2000\n\n")
            await self._write(writer, self._sse("hello", self._snapshot()))
            while queue in self._clients:
                try:
                    event, data = await asyncio.wait_for(queue.get(), _PING_INTERVAL)
                    await self._write(writer, self._sse(event, data))
                except TimeoutError:
                    await self._write(writer, b": ping\n\n")
        finally:
            self._clients.discard(queue)

    @staticmethod
    def _sse(event: str, data) -> bytes:
        return f"event: {event}\ndata: {json.dumps(data)}\n\n".encode()

    @staticmethod
    async def _write(writer, data: bytes) -> None:
        writer.write(data)
        async with asyncio.timeout(_WRITE_TIMEOUT):
            await writer.drain()

    async def _page(self, writer) -> None:
        nonce = secrets.token_urlsafe(16)
        html = _PAGE.read_text(encoding="utf-8").replace("__NONCE__", nonce).replace("__NAME__", escape(self._name))
        csp = (f"default-src 'none'; script-src 'nonce-{nonce}' 'self'; style-src 'nonce-{nonce}'; img-src data:; "
               "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        await self._respond(writer, 200, "text/html; charset=utf-8", html.encode(),
                            {"Content-Security-Policy": csp})

    async def _json(self, writer, status: int, data, extra=None) -> None:
        await self._respond(writer, status, "application/json", json.dumps(data).encode(), extra)

    async def _respond(self, writer, status, ctype, body: bytes, extra=None) -> None:
        headers = {"Content-Type": ctype, "Content-Length": str(len(body)), "Cache-Control": "no-store",
                   "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
                   "Connection": "close", **(extra or {})}
        head = f"HTTP/1.1 {status} {_REASONS[status]}\r\n" + "".join(f"{k}: {v}\r\n" for k, v in headers.items())
        await self._write(writer, head.encode("latin-1") + b"\r\n" + body)


async def _frame(reader) -> tuple[int, bytes]:
    """One WebSocket message from a browser."""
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
