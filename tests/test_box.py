import asyncio
import hashlib
import io
import json
import shutil
import struct
import subprocess
import time
import wave
from datetime import datetime
from pathlib import Path

import pytest
from test_accounts import add, body, make_key
from test_app import request, site, until  # noqa: F401

np = pytest.importorskip("numpy")
from buddy import box as module  # noqa: E402
from buddy.fleet import Fleet  # noqa: E402
from buddy.store import Store  # noqa: E402

LOUD = (np.sin(np.arange(1280) / 5) * 9000).astype("<i2").tobytes()
QUIET = (np.sin(np.arange(1280) / 5) * 30).astype("<i2").tobytes()


class FakeBox:
    """The desk box's side of the conversation."""

    def __init__(self, reader, writer):
        self.reader, self.writer = reader, writer
        self.told, self.sound, self.scenes, self.program, self.closed = [], 0, b"", b"", False
        self.task = asyncio.create_task(self.read())

    async def read(self):
        while True:
            try:
                first, size = await self.reader.readexactly(2)
                if size == 126:
                    size = struct.unpack(">H", await self.reader.readexactly(2))[0]
                data = await self.reader.readexactly(size)
            except asyncio.IncompleteReadError:
                self.closed = True
                return
            kind = first & 15
            if kind == 1:
                self.told.append(json.loads(data))
            elif kind == 2 and data[:1] == b"A":
                self.sound += len(data) - 1
            elif kind == 2 and data[:1] == b"F":
                self.program += data[1:]
            elif kind == 2:
                self.scenes += data[1:]
            elif kind == 8:
                self.closed = True

    def send(self, data, kind=2):
        head = bytes([128 | kind]) + (bytes([128 | len(data)]) if len(data) < 126 else b"\xfe" + struct.pack(">H", len(data)))
        self.writer.write(head + bytes(4) + data)

    def tap(self):
        self.send(b'{"t":"tap"}', 1)

    def states(self):
        return [t["state"] for t in self.told if t["t"] == "state"]


async def dial(port, key):
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write((f"GET /api/v1/box HTTP/1.1\r\nHost: bob\r\nAuthorization: {key['Authorization']}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                  "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
    assert b" 101 " in await reader.readuntil(b"\r\n\r\n")
    return FakeBox(reader, writer)


@pytest.fixture
async def desk(site, monkeypatch):
    buddy, port = site
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setparams((1, 2, 22050, 0, "NONE", ""))
        f.writeframes(bytes(22050))  # half a second
    monkeypatch.setattr(buddy.hub.voice, "say", lambda *a: out.getvalue(), raising=False)
    monkeypatch.setattr(buddy.hub.ears, "hear", lambda samples: ("Hey Bob, hello there.", True), raising=False)
    box = await dial(port, await make_key(port))
    yield buddy, port, box
    box.task.cancel()
    box.writer.close()


async def speak(box, loud=8, quiet=40):
    """Talk for a while, then stop talking, in real time but faster than speech."""
    box.send(QUIET)
    await asyncio.sleep(0.55)
    for piece in [LOUD] * loud + [QUIET] * quiet:
        box.send(piece)
        await asyncio.sleep(0.04)


async def test_a_whole_conversation(desk):
    buddy, port, box = desk
    await until(lambda: box.told)
    assert box.told[0]["t"] == "hello"
    box.tap()
    await until(lambda: box.states() == ["listening"])
    await speak(box)
    await until(lambda: box.states()[-2:] == ["talking", "idle"])
    assert box.states() == ["listening", "working", "idle", "talking", "idle"]
    assert [m["text"] for m in buddy.store.messages(9)] == ["Hello there.", "you said Hello there."]
    assert box.sound >= 16000  # the ding, and half a second of speech at the box's own rate
    wheel = Path(module.__file__).with_name("show") / "wheel.bin"
    assert box.scenes.startswith(wheel.read_bytes())


async def test_the_wake_word_starts_it_and_silence_ends_it(desk, monkeypatch):
    buddy, port, box = desk
    monkeypatch.setattr(buddy.hub.wake, "feed", lambda data: ["hey"] if data == LOUD else [], raising=False)
    box.send(LOUD)
    await until(lambda: box.states() == ["listening"])
    box.tap()  # nothing said yet, so this just stops it
    await until(lambda: box.states()[-1] == "idle")
    assert buddy.store.messages(9) == []


async def test_a_tap_stops_him_talking(desk, monkeypatch):
    buddy, port, box = desk
    message = buddy.store.add_message("alarm", "One is a sentence here. Two is a sentence here. Three is a sentence here. Four is a sentence here.")
    buddy.broadcast("msg", message)
    await until(lambda: box.states()[-1:] == ["talking"] and box.sound)
    box.tap()
    await until(lambda: box.states()[-1] == "idle")
    assert {"t": "hush"} in box.told
    sound = box.sound
    await asyncio.sleep(0.3)
    assert box.sound == sound


async def test_his_own_voice_does_not_stop_him(desk, monkeypatch):
    buddy, port, box = desk
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setparams((1, 2, 16000, 0, "NONE", ""))
        f.writeframes(bytes(16000 * 2 * 5))
    monkeypatch.setattr(buddy.hub.voice, "say", lambda *a: out.getvalue(), raising=False)
    monkeypatch.setattr(buddy.hub.wake, "sounds_like", lambda sound: [("stop", 0.2)] if len(sound) == 160000 else [], raising=False)
    monkeypatch.setattr(buddy.hub.wake, "feed", lambda data: ["stop"] if data == LOUD else [], raising=False)
    message = buddy.store.add_message("buddy", "A sentence that sounds like something else.")
    next(iter(buddy.hub.boxes))._talks.put_nowait((message["id"], False))
    await until(lambda: box.states()[-1:] == ["talking"] and box.sound)
    box.send(LOUD)
    await asyncio.sleep(0.3)
    assert box.states()[-1] == "talking" and {"t": "hush"} not in box.told
    await asyncio.sleep(1.4)  # by now it's someone else
    box.send(LOUD)
    await until(lambda: {"t": "hush"} in box.told and box.states()[-1] == "idle")


async def test_only_devices_may_connect_and_only_while_allowed(desk):
    buddy, port, box = desk
    for headers in (None, {}, {"Authorization": "Bearer bob_wrong"}):
        assert (await request(port, "GET", "/api/v1/box", headers=headers))[0] == 401
    await request(port, "POST", "/account/keys/delete", {"id": 1})
    await until(lambda: box.closed)
    await until(lambda: not buddy.hub.web._clients)


async def test_nonsense_from_a_box_is_survived(desk):
    _, port, box = desk
    for data in (b"", b"[]", b"3", b"{", b'{"t":5}', b"\xff\xfe"):
        box.send(data, 1)
    box.send(b"odd", 2)
    box.send(b"hi", 9)
    box.tap()
    await until(lambda: "listening" in box.states())


def test_the_recorded_scenes_match_show_js():
    here = Path(module.__file__).parent
    index = json.loads((here / "show/index.json").read_text())
    assert index["made_from"] == hashlib.sha256((here / "show.js").read_bytes()).hexdigest(), "run: node box/tools/make_show.js"
    assert all((here / f"show/{name}.bin").read_bytes()[0] == 1 for name in index["idle"] + index["actions"])


def test_speech_keeps_its_pitch_at_the_boxs_rate():
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setparams((1, 2, 22050, 0, "NONE", ""))
        f.writeframes((np.sin(2 * np.pi * 440 * np.arange(22050) / 22050) * 10000).astype("<i2").tobytes())
    got = np.frombuffer(module._samples(out.getvalue()), "<i2").astype(float)
    assert len(got) == 16000 and abs(np.abs(np.fft.rfft(got)).argmax() - 440) <= 1 and 9000 < got[4000:8000].max() < 11000


async def test_a_timer_counts_down_on_the_screen(desk):
    buddy, port, box = desk
    left = lambda: [t["left"] for t in box.told if t["t"] == "timer"]
    await until(lambda: left() == [0])
    buddy.store.add_reminder("timer", int(time.time()) + 600)
    buddy.store.add_reminder("walk the dog", int(time.time()) + 60)  # not a timer
    buddy.store.add_reminder("timer", int(time.time()) + 90000)  # too far off for a countdown
    buddy._changed()
    await until(lambda: len(left()) == 2)
    assert 597_000 < left()[-1] <= 600_000
    second = await dial(port, await make_key(port))
    await until(lambda: any(t["t"] == "timer" and t["left"] > 590_000 for t in second.told))
    second.task.cancel()
    second.writer.close()
    buddy.delete("reminders", next(r["id"] for r in buddy.store.reminders() if r["text"] == "timer"))
    await until(lambda: len(left()) == 3)
    assert left()[-1] == 0


async def test_the_screens_light(desk):
    buddy, port, box = desk
    lights = lambda: [{k: v for k, v in t.items() if k != "t"} for t in box.told if t["t"] == "light"]
    await until(lambda: lights() == [{"idle": "dim-off", "bright": 100, "moon": False, "show": False}])
    box.send(b'{"t":"hello","model":"x","version":"0.8.7"}', 1)
    await until(lambda: buddy.hub.fleet.boxes())
    known = body((await request(port, "GET", "/account"))[1])["boxes"]
    key = known[0]["id"]
    assert (known[0]["idle"], known[0]["bright"]) == ("dim-off", 100)
    for wrong in ({"idle": "never", "bright": 50}, {"idle": "off", "bright": 51}, {"idle": "off", "bright": "50"}, {"idle": "off", "bright": True}, {"idle": "off"}):
        assert (await request(port, "POST", "/boxes/light", {"id": key, **wrong}))[0] == 400
    assert (await request(port, "POST", "/boxes/light", {"id": 99, "idle": "off", "bright": 50}))[0] == 404
    assert (await request(port, "POST", "/boxes/light", {"id": key, "idle": "off", "bright": 20}))[0] == 200
    await until(lambda: lights()[-1] == {"idle": "off", "bright": 20, "moon": False, "show": True})
    buddy.hub.fleet.seen(key, "x", "0.8.8", True)  # an update keeps it
    assert buddy.hub.fleet.light(key) == {"idle": "off", "bright": 20, "moon": False}
    _, guest = await add(port, "guest")
    assert (await request(port, "POST", "/boxes/light", {"id": key, "idle": "on", "bright": 100}, headers=guest))[0] == 404


async def test_a_new_name(desk):
    buddy, port, box = desk
    box.send(b'{"t":"hello","model":"x","version":"0.9.1"}', 1)
    await until(lambda: buddy.hub.fleet.boxes())
    key = buddy.hub.fleet.boxes()[0]["id"]
    for wrong in ("", "  ", "x" * 33, "<b>"):
        assert (await request(port, "POST", "/account/keys/rename", {"id": key, "name": wrong}))[0] == 400
    assert (await request(port, "POST", "/account/keys/rename", {"id": 99, "name": "Kitchen"}))[0] == 404
    _, guest = await add(port, "guest")
    assert (await request(port, "POST", "/account/keys/rename", {"id": key, "name": "Mine"}, headers=guest))[0] == 404
    assert (await request(port, "POST", "/account/keys/rename", {"id": key, "name": " Kitchen "}))[0] == 200
    got = body((await request(port, "GET", "/account"))[1])
    assert got["keys"][0]["name"] == got["boxes"][0]["name"] == "Kitchen"
    await until(lambda: [b._who.device for b in buddy.hub.boxes] == ["Kitchen"])  # still connected, and knows it
    assert not box.closed


async def test_the_volume(desk):
    buddy, port, box = desk
    mine = lambda: buddy.hub.boxes_known()[0]
    told = lambda: [t["percent"] for t in box.told if t["t"] == "volume"]
    box.send(b'{"t":"hello","model":"x","version":"0.9.2"}', 1)
    await until(lambda: buddy.hub.fleet.boxes())
    key = mine()["id"]
    assert mine()["volume"] is None and (await request(port, "POST", "/boxes/volume", {"id": key, "percent": 40}))[0] == 409  # its program is too old
    box.send(b'{"t":"hello","model":"x","version":"0.9.2.1","volume":100}', 1)
    await until(lambda: mine()["volume"] == 100)
    for wrong in (101, -1, "40", 40.5, True, None):
        assert (await request(port, "POST", "/boxes/volume", {"id": key, "percent": wrong}))[0] == 400
    _, guest = await add(port, "guest")
    assert (await request(port, "POST", "/boxes/volume", {"id": key, "percent": 40}, headers=guest))[0] == 404
    before = box.sound
    assert (await request(port, "POST", "/boxes/volume", {"id": key, "percent": 40}))[0] == 200
    await until(lambda: told() == [40] and box.sound > before)  # with a ding, to hear it
    assert mine()["volume"] == 40
    box.send(b'{"t":"volume","percent":300}', 1)
    box.send(b'{"t":"volume","percent":65}', 1)  # a finger on the box
    await until(lambda: mine()["volume"] == 65)
    assert told() == [40]
    box.writer.close()
    await until(lambda: not mine()["on"])
    assert mine()["volume"] is None and (await request(port, "POST", "/boxes/volume", {"id": key, "percent": 40}))[0] == 409


async def test_bedtime(desk):
    buddy, port, box = desk
    mine = lambda: buddy.hub.boxes_known()[0]
    box.send(b'{"t":"hello","model":"x","version":"0.9.0"}', 1)
    await until(lambda: buddy.hub.fleet.boxes())
    key = mine()["id"]
    assert not mine()["sleeps"] and (await request(port, "POST", "/boxes/sleep", {"id": key}))[0] == 409  # its program is too old
    assert (await request(port, "POST", "/boxes/light", {"id": key, "idle": "on", "bright": 50, "moon": True}))[0] == 200
    await until(lambda: box.told[-1] == {"t": "light", "idle": "on", "bright": 50, "moon": True, "show": True})
    assert (await request(port, "POST", "/boxes/light", {"id": key, "idle": "on", "bright": 100}))[0] == 200
    assert buddy.hub.fleet.light(key)["moon"]
    box.send(b'{"t":"hello","model":"x","version":"0.9.1","sleeps":true}', 1)
    await until(lambda: mine()["sleeps"])
    _, guest = await add(port, "guest")
    assert (await request(port, "POST", "/boxes/sleep", {"id": key}, headers=guest))[0] == 404
    assert (await request(port, "POST", "/boxes/sleep", {"id": key}))[0] == 200
    await until(lambda: box.told[-1] == {"t": "sleep"})
    assert not mine()["asleep"]  # not until it says so
    box.send(b'{"t":"sleep"}', 1)
    await until(lambda: box.closed and mine()["asleep"])
    assert not mine()["on"] and (await request(port, "POST", "/boxes/sleep", {"id": key}))[0] == 409
    again = await dial(port, await make_key(port))  # another box doesn't change that
    again.send(b'{"t":"hello","model":"x","version":"0.9.1","sleeps":true}', 1)
    await until(lambda: len(buddy.hub.boxes_known()) == 2)
    assert mine()["asleep"]
    again.task.cancel()
    again.writer.close()
    buddy.hub.fleet.seen(key, "x", "0.9.1", True)
    assert not mine()["asleep"]


def test_boxes_from_before_have_a_light_too(tmp_path):
    store = Store(tmp_path / "a.db")
    store._write("CREATE TABLE boxes (key INTEGER PRIMARY KEY, model TEXT NOT NULL DEFAULT '', version TEXT NOT NULL DEFAULT '', wifi INTEGER NOT NULL DEFAULT 0, sent TEXT NOT NULL DEFAULT '')")
    store._write("INSERT INTO boxes (key, version) VALUES (3, '0.8.6')")
    for _ in range(2):
        fleet = Fleet(store)
    assert fleet.light(3) == {"idle": "dim-off", "bright": 100, "moon": False}


@pytest.mark.skipif(not shutil.which("g++"), reason="needs a C++ compiler")
def test_when_the_light_goes_off(tmp_path):
    source = Path(__file__).parent.parent / "box/test/light.cpp"
    subprocess.run(["g++", "-std=c++17", "-o", tmp_path / "light", source], check=True)
    assert subprocess.run([tmp_path / "light"], capture_output=True, text=True).stdout == "ok\n"


async def test_an_alarm_rings_until_it_is_stopped(desk, monkeypatch):
    buddy, port, box = desk
    monkeypatch.setattr(module, "_EVERY", 0.2)
    chime = len(module._chime())

    def due(text="timer"):
        buddy.store.add_reminder(text, 1)
        buddy.ring(datetime.now())

    async def rings(times=3):
        start = box.sound
        await until(lambda: box.sound > start + times * chime)

    async def silent():
        await until(lambda: not buddy.ringing and box.states()[-1] == "idle")
        await asyncio.sleep(0.5)  # longer than the pause before ringing starts again
        sound = box.sound
        await asyncio.sleep(0.5)
        assert box.sound == sound and box.states()[-1] == "idle"

    due()
    await rings()
    buddy._linger_until = 0
    buddy.rest(datetime.now())
    assert buddy.face == {"face": "excited", "caption": "Time's up!"}
    box.tap()
    await silent()

    heard = []
    monkeypatch.setattr(buddy.hub.wake, "feed", lambda data: [heard.pop()] if heard else [], raising=False)
    due("walk the dog")
    await until(lambda: box.states()[-1] == "talking")
    heard.append("stop")  # boB's own voice, saying what it's about
    box.send(QUIET)
    await rings()
    await asyncio.sleep(1)
    heard.append("stop")
    box.send(QUIET)
    await silent()

    due()
    await rings()
    heard.append("hey")  # misheard, or nothing followed: it goes on ringing
    box.send(QUIET)
    await until(lambda: box.states()[-1] == "listening")
    box.tap()
    await rings()
    monkeypatch.setattr(buddy.hub.ears, "hear", lambda samples: ("Hey Bob, turn it off please.", True), raising=False)
    heard.append("hey")
    box.send(QUIET)
    await until(lambda: box.states()[-1] == "listening")
    await speak(box)
    await silent()

    due()
    await rings()
    assert (await request(port, "POST", "/quiet", {}))[0] == 200  # from a page
    await silent()


async def test_a_box_that_connects_late_rings_too(desk):
    buddy, port, _ = desk
    buddy.store.add_reminder("tea", 1)
    buddy.ring(datetime.now())
    late = await dial(port, await make_key(port))
    await until(lambda: late.sound)
    late.task.cancel()
    late.writer.close()


async def test_only_the_loudest_box_answers(desk, monkeypatch):
    buddy, port, near = desk
    far, page = await dial(port, await make_key(port)), buddy.hub.floor
    heard = lambda size: (np.sin(np.arange(1280) / 5) * size).astype("<i2").tobytes()
    monkeypatch.setattr(buddy.hub.wake, "feed", lambda data: ["hey"] if len(data) == 2560 and max(np.frombuffer(data, "<i2")) > 1000 else [], raising=False)
    await until(lambda: page.microphones == 2)
    for box in (near, far):
        box.send(QUIET)
    far.send(heard(3000))  # noticed first, but quieter
    await asyncio.sleep(0.1)
    near.send(heard(9000))
    asking = asyncio.create_task(page.claim("a page", False, 9))
    await until(lambda: near.states() == ["listening"])
    assert not await asking
    await asyncio.sleep(0.2)
    far.send(heard(3000))  # a late report of the same words
    monkeypatch.setattr(buddy.hub.wake, "feed", lambda data: [], raising=False)
    await speak(near)
    await until(lambda: near.states()[-2:] == ["talking", "idle"])
    assert far.states() == [] and far.sound == 0
    assert [m["text"] for m in buddy.store.messages(9)] == ["Hello there.", "you said Hello there."]

    # Both ring, and both wait while one of them listens.
    monkeypatch.setattr(module, "_EVERY", 0.2)
    buddy.store.add_reminder("timer", 1)
    buddy.ring(datetime.now())
    await until(lambda: near.sound > 90000 and far.sound > 90000)
    near.tap()
    await until(lambda: near.states()[-1] == far.states()[-1] == "idle" and not buddy.ringing)
    far.task.cancel()
    far.writer.close()
    await until(lambda: page.microphones == 1 and len(buddy.hub.boxes) == 1)
    assert await page.claim("anyone", True, 0)  # alone, there's nobody to wait for


async def test_other_boxes_stop_ringing_while_one_listens(desk, monkeypatch):
    buddy, port, near = desk
    far = await dial(port, await make_key(port))
    monkeypatch.setattr(module, "_EVERY", 0.2)
    heard = []
    monkeypatch.setattr(buddy.hub.wake, "feed", lambda data: [heard.pop()] if heard else [], raising=False)
    buddy.store.add_reminder("timer", 1)
    buddy.ring(datetime.now())
    chime = len(module._chime())
    await until(lambda: near.sound > 3 * chime and far.sound > 3 * chime)
    heard.append("hey")  # only the near one heard it
    near.send(LOUD)
    await until(lambda: near.states()[-1] == "listening")
    await until(lambda: far.states()[-1] == "idle")
    sound = far.sound
    await asyncio.sleep(0.6)
    assert far.sound == sound and buddy.ringing
    near.tap()  # nothing said: both go on ringing
    await until(lambda: far.sound > sound and near.states()[-1] == "talking")
    far.task.cancel()
    far.writer.close()


async def test_he_listens_for_the_answer_to_his_own_question(desk, monkeypatch):
    buddy, port, box = desk
    replies = ["Goodnight.", "And then? A year helps too.", "What about? \U0001f60a"]
    monkeypatch.setattr(buddy.brain, "answer", lambda message, now: {"reply": (said := replies.pop()), "thought": "", "face": "curious", "asks": "too." in said})
    box.tap()
    await until(lambda: box.states() == ["listening"])
    await speak(box)

    async def answer(times):
        # The microphone never stops, so keep sending while he thinks and talks.
        for _ in range(200):
            if box.states().count("listening") == times:
                break
            box.send(QUIET)
            await asyncio.sleep(0.04)
        assert box.states()[-1] == "listening"
        await speak(box)

    sound = box.sound
    await answer(2)
    await answer(3)
    for _ in range(60):  # that wasn't a question, so he's done
        box.send(QUIET)
        await asyncio.sleep(0.04)
    assert box.states()[-1] == "idle" and box.states().count("listening") == 3 and replies == []
    assert [m["who"] for m in buddy.store.messages(9)] == ["me", "buddy"] * 3
    assert box.sound - sound <= 3 * 16000 + 100  # three replies, and no dings in between

    replies.append("Still there?")
    monkeypatch.setattr(buddy.hub.ears, "hear", lambda samples: ("Never mind.", True), raising=False)
    buddy.brain.dropped = False
    box.tap()
    await until(lambda: box.states()[-1] == "listening")
    await speak(box)
    await until(lambda: buddy.brain.dropped and box.states()[-1] == "idle")
    assert replies == ["Still there?"]


async def test_news_is_said_aloud_by_day_only(desk, monkeypatch):
    buddy, _, box = desk
    clock = datetime.now().astimezone()
    await until(lambda: buddy.hub.boxes)
    monkeypatch.setattr(buddy, "now", lambda: clock.replace(hour=23))
    buddy.tell("Dune is ready.")
    await asyncio.sleep(0.5)
    assert "talking" not in box.states()
    monkeypatch.setattr(buddy, "now", lambda: clock.replace(hour=12))
    buddy.tell("Dune is ready.")
    await until(lambda: "talking" in box.states() and box.sound)
