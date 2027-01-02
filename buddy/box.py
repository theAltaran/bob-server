"""The desk box: a small screen with a microphone and speaker, connected by one WebSocket.

The box only sends sound and taps, plays sound and draws. Everything else happens here, so changing how boB
behaves on it doesn't mean reloading the box. Its program is in box/, and box/README.md lists the messages.
"""

import asyncio
import io
import json
import logging
import random
import re
import time
import wave
from collections import deque
from collections.abc import Awaitable, Callable
from pathlib import Path

from buddy import VERSION, battery, firmware
from buddy.ears import RATE
from buddy.fleet import can_push

log = logging.getLogger("buddy.box")

_SHOW = Path(__file__).with_name("show")
_TEXT, _BINARY, _CLOSE, _PING, _PONG = 1, 2, 8, 9, 10
_PIECE = 0.08  # seconds of sound per microphone message
_BEFORE = 20  # pieces kept from before "Hey Bob" was noticed, so nothing said straight after it is lost
_RECENT = 13  # pieces to judge whether someone is talking
_FOLLOWS = 8  # answers in a row without "Hey Bob", or a television could keep boB talking all night
_EVERY = 3  # seconds from one alarm chime to the next
_AHEAD = 1.5  # seconds of speech to have waiting on the box: enough for a Wi-Fi hiccup
_ECHO = 0.3, 1.2  # seconds before and after boB says something like "stop" that hearing it is likely himself
_MIC_GAIN = 7  # steps of 6 dB, 0 to 7. This microphone is quiet: speech across a desk measured 0.002 at 4
_NAME = re.compile(r"^\W*(?:(?:hey|hay|hi|okay|a)\W+)?(?:bob|bobby|bobbie|bub|baub)\b[\s,.!?]*", re.I)
_ASKING = re.compile(r"\?[^\w.!]*$")  # ends with a question
_NOTHING = re.compile(r"^\W*(stop|cancel|never ?mind|forget it|nothing)\W*$", re.I)


class Box:
    def __init__(self, hub, who, send: Callable[[int, bytes], Awaitable[None]]) -> None:
        self._hub, self._who, self._send = hub, who, send
        self.key = who.key
        self.version = self._model = ""  # until it says
        self.updates = False  # whether this server has another version for it, which it can load over Wi-Fi
        self._offered = False
        self.sleeps = False  # whether its program knows how to
        self._gone = False  # to sleep
        self.volume: int | None = None  # in percent, once it says. The box keeps it, as it can be changed there too
        self._listener = hub.wake.listener() if hub.wake and hub.ears else None
        self._before: deque[bytes] = deque(maxlen=_BEFORE)
        self._take: dict | None = None  # what is being said to boB right now
        self._state = "idle"  # idle, listening, working, talking or updating
        self._claiming: asyncio.Task | None = None  # heard "Hey Bob", and finding out whether another box is nearer
        self._job: asyncio.Task | None = None  # working out what was said, or talking
        self._talks: asyncio.Queue[tuple[int, bool]] = asyncio.Queue()
        self._own: list[tuple[str, float]] = []  # when boB's own voice will sound like "stop" or "hey Bob"
        self._mood, self._busy = "content", False
        self._alarm = ""  # which part of an alarm is sounding: "words", "bell" or neither
        self._bell_since = 0.0
        self._scene_until = 0.0
        self._next_show = time.monotonic() + 8
        self._shows: list[str] = []
        self._question = 0  # the message to listen for an answer to, once it's been said
        self._follows = 0
        self._heard = 0.0  # when the microphone last sent something: it doesn't while it's off

    async def run(self, receive: Callable[[], Awaitable[tuple[int, bytes]]], updates: asyncio.Queue) -> None:
        log.info("%s's %s connected", self._who.name, self._who.device)
        await self._tell("hello", name=self._who.name, gain=_MIC_GAIN, mic=self._hub.ears is not None)
        snapshot = self._hub.snapshot(self._who)
        await self._update("face", snapshot["face"])
        self._ringing = bool(snapshot["ringing"])
        await self.light()
        await self._count_down(self._hub.buddy(self._who.user).timers())
        self._hub.boxes.add(self)
        self._hub.floor.microphones += self._listener is not None
        jobs = [asyncio.create_task(job) for job in (self._read(receive), self._watch(updates), self._idle(), self._speaker())]
        try:
            done, _ = await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
            for job in done:
                job.result()
        finally:
            self._hub.boxes.discard(self)
            self._hub.tell_box(self.key)  # it's off now
            self._hub.floor.microphones -= self._listener is not None
            for job in (*jobs, *filter(None, (self._job, self._claiming))):
                job.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)
            log.info("%s's %s disconnected", self._who.name, self._who.device)

    async def _tell(self, kind: str, **data) -> None:
        await self._send(_TEXT, json.dumps({"t": kind, **data}, ensure_ascii=False).encode())

    async def light(self, show: bool = False) -> None:
        """Its screen's light. `show`: someone is choosing it now, so it should light up."""
        await self._tell("light", **self._hub.fleet.light(self.key), show=show)

    async def set_volume(self, percent: int) -> None:
        """And let it be heard, unless it's busy."""
        self.volume = percent
        await self._tell("volume", percent=percent)
        if self._state == "idle":
            await self._send(_BINARY, b"A" + _ding())

    async def sleep(self) -> None:
        await self._tell("sleep")

    async def _count_down(self, timers: list[int]) -> None:
        """To the first of these on its screen. It counts by itself from there."""
        left = max(1, round((timers[0] - time.time()) * 1000)) if timers else 0
        await self._tell("timer", left=left if left <= 86400_000 else 0)

    async def _set(self, state: str, note: str = "") -> None:
        self._state = state
        await self._tell("state", state=state, note=note)

    # --- from the box ---

    async def _read(self, receive) -> None:
        while True:
            async with asyncio.timeout(30):  # it pings when it has nothing else to send
                kind, data = await receive()
            if kind == _CLOSE:
                return
            if kind == _PING:
                await self._send(_PONG, data)
            elif kind == _BINARY and len(data) % 2 == 0 and data:
                await self._sound(data)
            elif kind == _TEXT:
                await self._told(data)
                if self._gone:
                    return

    async def _told(self, data: bytes) -> None:
        try:
            told = json.loads(data)
            what = told.get("t")
        except (ValueError, AttributeError):
            return
        if what == "hello":
            self.version, self._model = _version(told.get("version")), str(told.get("model") or "")[:60]
            log.info("%s is a %s, version %s, last started because: %s%s", self._who.device, self._model or "box", self.version, str(told.get("why"))[:60],
                     ". Its touch screen isn't answering" if told.get("touch") == 0 else "")
            self.sleeps = told.get("sleeps") is True
            self.volume = _percent(told.get("volume"))
            self._hub.fleet.seen(self.key, self._model, self.version, told.get("updates") is True)
            if self.version != VERSION:
                log.warning("%s has version %s, but the server has %s. They should match", self._who.device, self.version, VERSION)
                self.updates = told.get("updates") is True and await asyncio.to_thread(firmware.program, self._model) is not None
                await self.offer()
                if told.get("updates") is not True:
                    await self._tell("state", state=self._state, note=f"I'm version {self.version} here, but {VERSION} on the server. Please update me")
            self._hub.tell_box(self.key)
        if what == "battery" and type(told.get("mv")) is int and 0 <= told["mv"] <= 6000:
            self._hub.measured(self._who, told["mv"])
        if what == "update" and self._offered and self._state != "updating":  # someone tapped Update on it, or it needn't ask
            self._hub.fleet.tried(self.key)
            for job in filter(None, (self._job, self._claiming)):
                job.cancel()
            self._take, self._state = None, "updating"
            self._job = _quietly(self._update_box())
            self._hub.tell_box(self.key)
        if what == "failed" and self._state == "updating":
            log.warning("%s could not update: %s", self._who.device, str(told.get("why"))[:100])
            self._hub.fleet.tried(self.key, failed=True)
            self._job.cancel()
            await self._set("idle")
            self._hub.tell_box(self.key)
        if what == "volume" and _percent(told.get("percent")) is not None:  # someone slid a finger on it
            self.volume = told["percent"]
            self._hub.tell_box(self.key)
        if what == "sleep":  # its button, or ours in Settings. It stays away until someone touches it
            log.info("%s went to sleep", self._who.device)
            self._hub.fleet.asleep(self.key)
            self._gone = True
        if what == "tap":
            if self._state == "talking" and self._alarm:
                self._hub.buddy(self._who.user).quiet()
            if self._state == "talking":
                log.info("%s was tapped and went quiet", self._who.device)
                await self._hush()
            elif self._state == "listening":
                await self._finish()
            elif self._state == "idle":
                await self._listen([])
        elif what == "muted" and self._state == "listening":
            self._take = None
            await self._set("idle")

    async def _sound(self, data: bytes) -> None:
        if self._hub.ears is None:
            return
        self._before.append(data)
        self._heard = time.monotonic()
        if self._listener:
            for word in await asyncio.to_thread(self._listener.feed, data):
                if self._state == "talking" and any(word == own and -_ECHO[0] < time.monotonic() - at < _ECHO[1] for own, at in self._own):
                    log.info("%s took no notice of its own voice, which sounded like %r", self._who.device, word)
                    continue
                if word == "stop" and self._state == "talking":
                    if self._alarm == "words":
                        continue  # likely boB himself: reading out "walk the dog" sounds like it
                    if self._alarm:
                        if time.monotonic() - self._bell_since < 1:
                            continue  # the end of those words
                        self._hub.buddy(self._who.user).quiet()
                    log.info("%s heard \"stop\" and went quiet", self._who.device)
                    await self._hush()
                elif word == "hey" and self._state in ("idle", "talking"):
                    if self._claiming is None or self._claiming.done():
                        self._claiming = _quietly(self._claim())
        take, now = self._take, time.monotonic()
        if take is None:
            return
        take["pieces"].append(data)
        take["loudest"] = max(take["loudest"], _loudness(data))
        talking = await asyncio.to_thread(self._hub.ears.speaking, b"".join(list(self._before)[-_RECENT:]))
        if self._take is not take:
            return
        if now - take["start"] > (0.15 if take["follow"] else 0.5) and talking:  # after the ding
            take["spoke"], take["last"] = True, now
        if now - (take["last"] if take["spoke"] else take["start"]) > (1.2 if take["spoke"] else 6) or now - take["start"] > 30:
            await self._finish()

    async def offer(self) -> None:
        """Ask on its screen whether to update, once an admin has sent this version to it. Or to just do it, if they said so."""
        if not self.updates or self.updating or not self._hub.fleet.sent(self.key):
            return
        if can_push(self.version) and self._hub.fleet.pushed(self.key):
            self._offered = True
            await self._tell("offer", version=VERSION, now=True)  # it waits until nobody needs it
        elif not self._offered:
            self._offered = True
            await self._tell("offer", version=VERSION)

    @property
    def updating(self) -> bool:
        return self._state == "updating"

    async def _update_box(self) -> None:
        """Send it this server's program. It checks it, restarts, and connects again."""
        program = await asyncio.to_thread(firmware.program, self._model)
        if program is None:
            return await self._set("idle", "I can't find the update on the server")
        log.info("updating %s from %s to %s", self._who.device, self.version, VERSION)
        await self._tell("update", size=len(program), model=self._model)
        for at in range(0, len(program), 4096):
            await self._send(_BINARY, b"F" + program[at:at + 4096])
        await asyncio.sleep(90)  # it's gone long before this
        log.warning("%s got the update, but didn't restart", self._who.device)
        await self._set("idle")

    # --- hearing you out ---

    async def _claim(self) -> None:
        noticed = time.monotonic()
        mine = await self._hub.floor.claim(self, True, _voice_loudness(self._before)) and not self._others("listening")
        if mine and self._state in ("idle", "talking"):
            await self._listen(list(self._before), noticed)
        elif not mine:
            log.info("%s left it to another", self._who.device)
            if self._state == "talking":
                await self._hush()  # you're talking to one of us, so the rest keep quiet

    def _others(self, *states: str) -> bool:
        """Whether another of this person's boxes is doing one of these."""
        return any(b is not self and b._who.user == self._who.user and b._state in states for b in self._hub.boxes)

    async def _listen(self, before: list[bytes], since: float | None = None, follow: bool = False) -> None:
        if self._state == "talking":
            await self._hush()
        if self._hub.ears is None:
            return
        self._take = {"pieces": before, "start": since or time.monotonic(), "last": 0.0, "spoke": False, "loudest": 0.0, "follow": follow}
        self._follows = self._follows + 1 if follow else 0
        await self._end_scene()
        await self._set("listening")
        if not follow:  # after a question people answer at once, and it would be in the way
            await self._send(_BINARY, b"A" + _ding())

    async def _finish(self) -> None:
        take, self._take = self._take, None
        if take is None:
            return await self._set("idle")
        log.info("%s listened for %.1f seconds, %s, loudest %.4f", self._who.device, time.monotonic() - take["start"],
                 "someone spoke" if take["spoke"] else "nobody spoke", take["loudest"])
        if not take["spoke"]:
            return await self._set("idle", "" if take["follow"] else "I didn't hear anything")
        await self._set("working")
        self._job = _quietly(self._answer(b"".join(take["pieces"])[-60 * RATE * 2:]))

    async def _answer(self, samples: bytes) -> None:
        note = ""
        try:
            heard = await self._hub.listen(samples)
            text, clear = heard or ("", False)
            text = _NAME.sub("", text).strip()
            if not text:
                note = "I heard something, but no words"
            elif self._hub.buddy(self._who.user).quiets(text):
                self._hub.buddy(self._who.user).quiet()
            elif _NOTHING.match(text):
                self._hub.buddy(self._who.user).brain.drop()
            else:
                level = battery.asked(text, [self._who.device]) and self._hub.battery(self.key)
                if level and level["percent"] is not None:
                    await self._tell("battery", percent=level["percent"])
                answer = self._hub.receive(self._who, text[0].upper() + text[1:2000], not clear)
                if answer is None:
                    note = "Slow down a little!"
                else:
                    got = await answer
                    if self._hub.voice:
                        self._question = got["id"] if got["asks"] or _ASKING.search(got["reply"]) else 0
                        self._talks.put_nowait((got["id"], False))
                    else:
                        note = got["reply"]
        except OSError:
            raise
        except Exception:
            log.exception("could not answer the box")
            note = "Something went wrong"
        await self._set("idle", note)

    # --- talking ---

    async def _speaker(self) -> None:
        while True:
            try:
                message, alarm = await asyncio.wait_for(self._talks.get(), 0.3)
            except TimeoutError:
                if self._ringing and self._state == "idle" and not self._others("listening", "working"):
                    self._job = _quietly(self._ring())
                    await asyncio.wait([self._job])
                continue
            while self._state in ("listening", "working", "updating"):
                await asyncio.sleep(0.1)
            self._job = _quietly(self._talk(message, alarm))
            await asyncio.wait([self._job])

    async def _talk(self, message: int, alarm: bool) -> None:
        """Say a message, a sentence at a time, never getting far ahead of the speaker."""
        self._alarm = "words" if alarm else ""
        await self._set("talking")
        until, self._own = time.monotonic(), []
        double = self._hub.wake.listener() if self._listener else None  # hears it all before the microphone does

        async def play(sound: bytes) -> None:
            nonlocal until
            for at in range(0, len(sound), 2560):
                piece = sound[at:at + 2560]
                until = max(until, time.monotonic()) + len(piece) / 2 / RATE
                await self._send(_BINARY, b"A" + piece)
                await asyncio.sleep(max(0, until - time.monotonic() - _AHEAD))

        async def expect(sound: bytes) -> None:
            if double:
                found, start = await asyncio.to_thread(double.sounds_like, sound), max(until, time.monotonic())
                self._own += [(word, start + at) for word, at in found]

        try:
            await expect(bytes(4 * RATE + RATE // 2))  # it needs two seconds before it can judge
            if alarm:
                await play(_chime())
            n, parts = 0, 1
            while n < parts:
                got = await self._hub.speak(self._who, message, n)
                if got is None:
                    break
                sound = await asyncio.to_thread(_samples, got[0])
                await expect(sound)
                await play(sound)
                parts, n = got[1], n + 1
            await expect(bytes(2 * RATE))  # the last word can be noticed a moment late
            await asyncio.sleep(max(0, until - time.monotonic() + 0.3))
        except OSError:
            raise
        except Exception:
            log.exception("could not talk")
        await self._set("idle")
        if (message == self._question and self._follows < _FOLLOWS and time.monotonic() - self._heard < 1
                and self._talks.empty() and not self._others("listening")):
            self._before.clear()  # boB's own voice
            await self._listen([], follow=True)

    async def _ring(self) -> None:
        """Until someone stops it. The gaps leave room to be told to."""
        self._alarm, self._bell_since = "bell", time.monotonic()
        await self._set("talking")
        chime = _chime()
        while self._ringing:
            for at in range(0, len(chime), 2560):
                await self._send(_BINARY, b"A" + chime[at:at + 2560])
            await asyncio.sleep(_EVERY)
            if not self._talks.empty() or self._others("listening", "working"):
                break  # something to say or someone to hear, then back to this
        await self._set("idle")

    async def _hush(self) -> None:
        if self._job:
            self._job.cancel()
        while not self._talks.empty():
            self._talks.get_nowait()
        await self._tell("hush")
        await self._set("idle")

    # --- what boB is up to ---

    async def _watch(self, updates: asyncio.Queue) -> None:
        checked = time.monotonic()
        while True:
            try:
                event, data = await asyncio.wait_for(updates.get(), 10)
            except TimeoutError:
                event = data = None
                await self._send(_PING, b"")
            if event == "account" or time.monotonic() - checked > 15:
                checked = time.monotonic()
                who = self._hub.accounts.fresh(self._who)
                if who is None:
                    return await self._send(_CLOSE, b"")  # its key was removed
                self._who = who  # it may have a new name
            if event:
                await self._update(event, data)

    async def _update(self, event: str, data) -> None:
        if event == "face":
            self._mood = data["face"]
            await self._tell("face", face=data["face"], caption=data["caption"])
        elif event == "scene":
            await self._play(data)
        elif event == "busy":
            if data and not self._busy:
                await self._play("wheel")  # a figure runs while boB thinks
            elif self._busy and not data:
                await self._tell("end", scene="wheel")
            self._busy = data
        elif event == "timers":
            await self._count_down(data)
        elif event == "ringing":
            self._ringing = bool(data)
            if not data and self._alarm and self._state == "talking":
                await self._hush()  # stopped from somewhere else
        elif event == "msg" and (data["who"] == "alarm" or data.get("aloud")):
            self._talks.put_nowait((data["id"], data["who"] == "alarm"))

    async def _play(self, name: str) -> None:
        path = _SHOW / f"{name}.bin"
        if self._state in ("listening", "updating") or not re.fullmatch(r"\w+", name) or not path.is_file():
            return
        data = path.read_bytes()
        self._scene_until = time.monotonic() + (0 if name == "wheel" else 15)
        await self._tell("scene", scene=name, size=len(data))
        for at in range(0, len(data), 4096):
            await self._send(_BINARY, b"S" + data[at:at + 4096])

    async def _end_scene(self) -> None:
        self._scene_until = 0.0
        await self._tell("end")

    async def _idle(self) -> None:
        """When boB is content and nobody needs it, stick figures put on a show."""
        names = json.loads((_SHOW / "index.json").read_text())["idle"]
        while True:
            await asyncio.sleep(0.5)
            now = time.monotonic()
            if self._state != "idle" or self._busy or self._mood != "content" or now < self._scene_until:
                self._next_show = max(self._next_show, now + 6)
            elif now > self._next_show:
                if not self._shows:
                    self._shows = random.sample(names, len(names))  # every scene once before any repeats
                self._next_show = now + 6 + random.random() * 10
                await self._play(self._shows.pop())


def _version(told: object) -> str:
    """What a box says it is. Up to 0.6 they counted 2, 3, 4..., and the very first said nothing."""
    text = told if isinstance(told, str) and re.fullmatch(r"[\w.-]{1,20}", told, re.ASCII) else "1"
    return f"0.{text}" if text.isdigit() else text


def _percent(told: object) -> int | None:
    return told if type(told) is int and 0 <= told <= 100 else None


def _quietly(work) -> asyncio.Task:
    """Run something on the side. If the box disconnects midway, the reading loop notices and ends everything."""
    task = asyncio.create_task(work)
    task.add_done_callback(lambda t: t.cancelled() or t.exception())
    return task


# --- sound ---

def _loudness(data: bytes) -> float:
    import numpy as np

    sound = np.frombuffer(data, "<i2").astype("float32") / 32768
    return float(np.sqrt(np.mean((sound - sound.mean()) ** 2)))


def _voice_loudness(pieces) -> float:
    """How loud the loudest moment was, without the room's steady noise."""
    levels = [_loudness(p) for p in pieces if p]
    return max(0.0, max(levels) ** 2 - min(levels) ** 2) ** 0.5 if levels else 0.0


def _samples(wav: bytes) -> bytes:
    """A WAV as the box plays it: 16 kHz, 16-bit, mono."""
    import numpy as np

    with wave.open(io.BytesIO(wav)) as f:
        rate, sound = f.getframerate(), np.frombuffer(f.readframes(f.getnframes()), "<i2").astype("float32")
    if rate == RATE or not len(sound):
        return sound.astype("<i2").tobytes()
    size = round(len(sound) * RATE / rate)
    padded = np.concatenate([sound, np.zeros(rate // 10, "float32")])  # or the end would leak into the start
    whole = round(len(padded) * RATE / rate)
    waves = np.fft.rfft(padded)[: whole // 2 + 1]
    out = np.fft.irfft(np.pad(waves, (0, whole // 2 + 1 - len(waves))), whole) * whole / len(padded)
    return np.clip(out[:size], -32768, 32767).astype("<i2").tobytes()


def _tones(notes: list[tuple[float, float]], loud: float) -> bytes:
    import numpy as np

    out = []
    for hz, secs in notes:
        t = np.arange(int(secs * RATE)) / RATE
        out.append(np.sin(2 * np.pi * hz * t) * np.minimum(t / 0.01, 1) * np.exp(-t / secs * 3) * loud)
    return (np.concatenate(out) * 32767).astype("<i2").tobytes()


def _ding() -> bytes:
    return _tones([(660, 0.07), (990, 0.14)], 0.2)


def _chime() -> bytes:
    return _tones([(880, 0.22), (1175, 0.22)] * 2 + [(1, 0.3)], 0.35)
