import asyncio
import io
import json
import time
import wave
from datetime import datetime

import pytest

from buddy.app import Hub
from buddy.brain import BrainError
from buddy.mind import Mind
from buddy.store import Store
from buddy.weather import Weather


class FakeBrain:
    scene = ""

    def connect(self, home):
        self.link = home

    def drop(self):
        self.dropped = True

    def answer(self, message, now):
        if message["text"] == "boom":
            raise BrainError("offline")
        return {"reply": f"you said {message['text']}", "thought": "hm", "face": "happy"}


class FakeEars:
    def speaking(self, samples):
        return max(samples[-2560:], default=0) > 0 and abs(int.from_bytes(samples[-2:], "little", signed=True)) > 100

    def hear(self, samples):
        return f"{len(samples)} bytes", False


class FakeWake:
    def listener(self):
        return self

    def feed(self, samples):
        return ["hey"] if samples == b"hey bob!" else []

    def sounds_like(self, samples):
        return []


class FakeVoice:
    default = "one"

    def labels(self):
        return {"one": "One", "two": "Two"}

    def say(self, sentence, name="", speed=""):
        self.last = name, speed
        out = io.BytesIO()
        with wave.open(out, "wb") as f:  # ten seconds long, and holding the words
            f.setparams((1, 1, 100, 0, "NONE", ""))
            f.writeframes(sentence.encode().ljust(1000))
        return out.getvalue()


COOKIE = {}  # signed in as the first person


@pytest.fixture
async def site(tmp_path):
    store = Store(tmp_path / "b.db")
    hub = Hub(store, lambda store: FakeBrain(), mind=Mind(store, "http://ollama:11434", "small:3b"), weather=Weather(store), name="<Bud>", voice=FakeVoice(), ears=FakeEars(), wake=FakeWake(), domains=("mine.org",))
    COOKIE["Cookie"] = "bob_session=" + hub.accounts.setup(hub.accounts.setup_code, "Al", "correct horse", "")
    server = await asyncio.start_server(hub.web.handle, "127.0.0.1", 0)
    buddy = hub.buddy(1)
    buddy.hub = hub
    yield buddy, server.sockets[0].getsockname()[1]
    for user in list(hub._buddies):
        hub.forget(user)
    server.close()


async def request(port, method, path, data=None, host="bob.local:8080", ctype="application/json", headers=None):
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    body = data if isinstance(data, bytes) else b"" if data is None else json.dumps(data).encode()
    writer.write(f"{method} {path} HTTP/1.1\r\nHost: {host}\r\nContent-Type: {ctype}\r\nContent-Length: {len(body)}\r\n".encode()
                 + "".join(f"{k}: {v}\r\n" for k, v in (COOKIE if headers is None else headers).items()).encode() + b"\r\n" + body)
    raw = await asyncio.wait_for(reader.read(), 5)
    writer.close()
    return int(raw.split()[1]), raw.decode(errors="replace")


async def until(check):
    async with asyncio.timeout(5):
        while not check():
            await asyncio.sleep(0.01)


async def test_message_is_answered_and_saved(site):
    buddy, port = site
    assert (await request(port, "POST", "/send", {"text": " hi "}))[0] == 200
    await until(lambda: len(buddy.store.messages(9)) == 2 and not buddy._busy)
    assert [(m["who"], m["text"]) for m in buddy.store.messages(9)] == [("me", "hi"), ("buddy", "you said hi")]
    assert buddy.store.thoughts(9)[0]["text"] == "hm"


async def test_brain_outage_is_explained_and_survived(site):
    buddy, port = site
    for text in ("boom", "ok"):
        await request(port, "POST", "/send", {"text": text})
    await until(lambda: len(buddy.store.messages(9)) == 4)
    assert {m["who"] for m in buddy.store.messages(9)} == {"me", "notice", "buddy"}


async def test_other_websites_cannot_use_it(site):
    buddy, port = site
    assert (await request(port, "GET", "/", host="evil.example.com"))[0] == 403
    assert (await request(port, "POST", "/send", {"text": "x"}, ctype="text/plain"))[0] == 415
    for host in ("notmine.org", "mine.org.evil.com"):
        assert (await request(port, "GET", "/", host=host))[0] == 403
    for host in ("bob.mine.org", "mine.org:443", "192.168.1.111:8080", "bob", "bob.local:8080", "[::1]:8080"):
        status, page = await request(port, "GET", "/", host=host)
        assert status == 200 and "&lt;Bud&gt;" in page and "__N" not in page
    assert buddy.store.messages(9) == []


async def test_page_scripts_are_served(site):
    _, port = site
    for name, has in (("mic.js", "registerProcessor"), ("show.js", "SCENES")):
        status, raw = await request(port, "GET", "/" + name)
        assert status == 200 and "text/javascript" in raw and has in raw
    assert (await request(port, "GET", "/web.py"))[0] == 404


async def test_bad_requests(site):
    _, port = site
    for path, data, status in [("/send", {"text": " "}, 400), ("/send", {"text": "x" * 3000}, 413), ("/nope", {}, 404),
                               ("/delete", {"table": "messages", "id": 1}, 400), ("/delete", {"table": "facts", "id": "1"}, 400)]:
        assert (await request(port, "POST", path, data))[0] == status


async def test_delete_from_the_page(site):
    buddy, port = site
    buddy.store.add_fact("The user likes tea")
    assert (await request(port, "POST", "/delete", {"table": "facts", "id": 1}))[0] == 200
    assert buddy.store.facts() == []


async def test_reminders_ring_once_and_repeats_move_on(site):
    buddy, _ = site
    now = datetime(2026, 12, 28, 14, 30)
    buddy.store.add_reminder("tea", int(now.timestamp()) - 5)
    buddy.store.add_reminder("walk", int(now.timestamp()) - 3 * 86400, "daily")
    buddy.store.add_reminder("later", int(now.timestamp()) + 60)
    buddy.ring(now)
    buddy.ring(now)
    assert [m["text"].split(" (")[0] for m in buddy.store.messages(9)] == ["⏰ Reminder: walk", "⏰ Reminder: tea"]
    assert [(r["text"], r["due"] > now.timestamp()) for r in buddy.store.reminders()] == [("later", True), ("walk", True)]


async def test_messages_can_be_heard_a_sentence_at_a_time(site):
    buddy, port = site
    mine = buddy.store.add_message("me", "secret")["id"]
    reply = buddy.store.add_message("buddy", "It is nearly time for tea! \u23f0\n\u2022 boB says hi")["id"]
    status, raw = await request(port, "GET", f"/voice/{reply}/1")
    assert status == 200 and "X-Parts: 2" in raw and raw.rstrip().endswith("Bob says hi")
    for path in (f"/voice/{mine}/0", f"/voice/{reply}/2", "/voice/999/0", "/voice/x/0"):
        assert (await request(port, "GET", path))[0] == 404
    buddy.hub.voice = None
    assert (await request(port, "GET", f"/voice/{reply}/0"))[0] == 404
    assert buddy.hub.abilities()["voice"] is False


async def test_recordings_become_words_but_are_not_sent_yet(site):
    buddy, port = site
    raw = "application/octet-stream"
    status, got = await request(port, "POST", "/listen", b"ab" * 50_000, ctype=raw)
    assert status == 200 and "100000 bytes" in got and '"unsure": true' in got
    assert buddy.store.messages(9) == []
    assert (await request(port, "POST", "/listen", b"abc", ctype=raw))[0] == 400
    assert (await request(port, "POST", "/listen", b"abcd"))[0] == 415
    assert (await request(port, "POST", "/listen", b"abcd", host="evil.example.com", ctype=raw))[0] == 403
    buddy.hub.ears = None
    assert (await request(port, "POST", "/listen", b"abcd", ctype=raw))[0] == 404


async def test_wake_word_socket(site):
    buddy, port = site

    async def dial(origin, host="bob.local"):
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(f"GET /wake HTTP/1.1\r\nHost: {host}\r\nOrigin: {origin}\r\nCookie: {COOKIE['Cookie']}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                     "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\nSec-WebSocket-Version: 13\r\n\r\n".encode())
        return reader, writer, (await reader.readuntil(b"\r\n\r\n")).decode()

    def frame(data, kind=2):
        mask = b"\x01\x02\x03\x04"
        return bytes([128 | kind, 128 | len(data)]) + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data))

    assert " 403 " in (await dial("https://evil.example.com"))[2]
    reader, writer, head = await dial("https://bob.local")
    assert " 101 " in head and "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=" in head
    writer.write(frame(b"quiet...") + frame(b"hey bob!") + frame(b"", 8))
    assert await asyncio.wait_for(reader.read(), 5) == b"\x81\x03hey\x88\x00"
    writer.close()
    buddy.hub.wake = None
    assert " 404 " in (await dial("https://bob.local"))[2]


async def test_reaction_ends_five_seconds_after_talking(site, monkeypatch):
    buddy, port = site
    noon, clock = datetime(2026, 1, 1, 12), time.monotonic()
    monkeypatch.setattr("buddy.app.time.monotonic", lambda: clock)

    def face_after(seconds):
        nonlocal clock
        clock += seconds
        buddy.rest(noon)
        return buddy.face["face"]

    buddy.react("happy", "hm")
    assert face_after(4) == "happy"
    buddy.spoke(1, 0, 10)
    buddy.spoke(1, 0, 10)  # a second device says it too
    assert face_after(9) == "happy"
    buddy.spoke(1, 1, 10)  # fetched a little early: it starts when the first sentence ends
    assert face_after(15) == "happy"
    assert face_after(2) == "content"


async def test_telling_an_alarm_to_stop(site):
    buddy, port = site
    enough = ["stop", "Stop!", "okay bob, stop it", "turn off the alarm", "turn it off please", "Thanks", "shut up", "cancel the timer", "that's enough"]
    other = ["stop the washing machine", "turn off the kitchen lights", "what time is it", "thanks, and what's the weather?", "cancel tea"]
    assert not any(buddy.quiets(text) for text in enough)  # nothing is ringing
    buddy.store.add_reminder("tea", 1)
    buddy.ring(datetime.now())
    assert [t for t in enough if not buddy.quiets(t)] == [] and [t for t in other if buddy.quiets(t)] == []
    await buddy.receive("what time is it", False, lambda: False)
    assert buddy.ringing == "tea"
    got = await buddy.receive("okay, stop", False, lambda: False)
    assert buddy.ringing == "" and got["ok"] and got["reply"] == "Okay, I've stopped it."
