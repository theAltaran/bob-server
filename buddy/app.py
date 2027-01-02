"""Ties it together: messages in, replies and faces out, reminders on time."""

import asyncio
import getpass
import io
import json
import logging
import os
import re
import statistics
import sys
import threading
import time
import wave
import zoneinfo
from collections import deque
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from buddy import VERSION, battery, firmware
from buddy import ears as hearing
from buddy import personality
from buddy import voice as voices
from buddy import wake as waking
from buddy.accounts import Accounts, Refused, Who
from buddy.brain import Brain, BrainError
from buddy.fleet import BRIGHT, Fleet, IDLE, can_push
from buddy.floor import Floor
from buddy.guard import Guard
from buddy.home import Home, connected, protected, tidy_address
from buddy.mail import Mail
from buddy.mind import Mind
from buddy.seerr import Seerr, SeerrError
from buddy.signin import SignIn
from buddy.store import Store
from buddy.weather import Weather
from buddy.web import Web
from buddy.when import next_repeat, say_when

log = logging.getLogger("buddy")

_NAME, _PORT = "boB", 8090  # the port is in compose.yml too
_LINGER = 5  # seconds a reaction stays up, after boB stops talking, before the resting face returns
_HISTORY = 200
#: Said while an alarm rings, any of these stops it. Anything longer is an ordinary message.
_ENOUGH = re.compile(
    r"\W*(?:(?:ok|okay|hey|alright|all right|please|bob)\W+)*"
    r"(?:(?:be )?quiet|silence|(?:that['’]?s )?enough|shut up|hush|shush|dismiss|never ?mind|forget it|nothing|got it|thanks|thank you|ok|okay|alright"
    r"|(?:stop|cancel|silence|dismiss|end|turn off|shut off)(?: (?:it|that|(?:(?:the|my|this|that) )?(?:alarm|timer|reminder|ringing|beeping|dinging|noise)))?"
    r"|(?:turn|shut) (?:it|that|(?:the|my) (?:alarm|timer|reminder)) (?:off|up))"
    r"(?:\W+(?:now|please|bob|thanks|thank you))*\W*", re.I)


class Buddy:
    """One person's boB: their chat, memory, reminders and lists, and the mood he's in with them."""

    def __init__(self, store: Store, brain: Brain, broadcast: Callable[[str, object], None]) -> None:
        self.store, self.brain, self.broadcast = store, brain, broadcast
        self.face = {"face": "content", "caption": ""}  # the page draws it
        self._inbox: asyncio.Queue[tuple[dict, Callable[[], bool], asyncio.Future]] = asyncio.Queue(maxsize=10)
        self._busy = False
        self.ringing = ""  # what the alarm is about, until someone stops it
        self._linger_until = self._talking_until = 0.0
        self._spoken = (0, -1)  # the last message said aloud, and how far

    def now(self) -> datetime:
        """The time where this person is."""
        return datetime.now(self.store.zone())

    # --- what the page sees ---

    def state(self) -> dict:
        return {"facts": self.store.facts(), "reminders": self.store.reminders(), "items": self.store.items()}

    def timers(self) -> list[int]:
        """When each timer rings, the next one first. Desk boxes count down to it."""
        return [r["due"] for r in self.store.reminders() if r["text"] == "timer"]

    def _changed(self) -> None:
        self.broadcast("state", self.state())
        self.broadcast("timers", self.timers())

    def snapshot(self) -> dict:
        return {"history": self.store.messages(_HISTORY), "thoughts": self.store.thoughts(60), "state": self.state(),
                "busy": self._busy, "face": self.face, "ringing": self.ringing,
                "timezone": self.store.setting("timezone")}

    def receive(self, text: str, unsure: bool, may_use_home: Callable[[], bool], boxes: list[dict] = ()) -> asyncio.Future | None:
        """Queue a message. `boxes`: see battery.py. The result is the answer; None means the queue is full."""
        if self._inbox.full():
            return None
        answer = asyncio.get_running_loop().create_future()
        self._inbox.put_nowait(({**self.say("me", text), "unsure": unsure, "boxes": list(boxes)}, may_use_home, answer))
        self._set_busy(True)
        return answer

    def delete(self, table: str, row_id: int) -> None:
        self.store.delete(table, row_id)
        self._changed()

    def say(self, who: str, text: str, asks: bool = False) -> dict:
        """`asks`: he's waiting for an answer, so whatever says this aloud should listen for one."""
        message = {**self.store.add_message(who, text), **({"asks": True} if asks else {})}
        self.broadcast("msg", message)
        return message

    def tell(self, text: str) -> None:
        """Something they didn't just ask for. Desk boxes say it aloud, unless it's night."""
        self.broadcast("msg", {**self.store.add_message("news", text), "aloud": 8 <= self.now().hour < 22})
        if not self._busy and not self.ringing:
            self.react("excited", text if len(text) < 60 else "I have news!", 60)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.broadcast("busy", busy)

    def show(self, face: str, caption: str = "") -> None:
        new = {"face": face, "caption": caption}
        if new != self.face:
            self.face = new
            self.broadcast("face", new)

    def react(self, face: str, caption: str, linger: float = _LINGER) -> None:
        self._linger_until = time.monotonic() + linger
        self.show(face, caption)

    def quiet(self) -> None:
        """Stop the alarm, everywhere it's ringing."""
        if self.ringing:
            self.ringing = ""
            self._linger_until = time.monotonic() + _LINGER
            self.broadcast("ringing", "")

    def quiets(self, text: str) -> bool:
        """Is this only someone telling the alarm to stop?"""
        return bool(self.ringing and _ENOUGH.fullmatch(text))

    def spoke(self, message: int, part: int, seconds: float) -> None:
        """A sentence is about to be said aloud: keep the reaction up until it's over."""
        if (message, part) <= self._spoken:
            return  # another page or device saying the same thing
        self._spoken = message, part
        self._talking_until = max(self._talking_until, time.monotonic()) + seconds
        self._linger_until = max(self._linger_until, self._talking_until + _LINGER)

    # --- the loops ---

    async def talk(self) -> None:
        while True:
            message, may_use_home, answer = await self._inbox.get()
            shown = None
            if self.quiets(message["text"]):
                self.quiet()
                shown = self.say("buddy", "Okay, I've stopped it.")
                self.react("happy", "Peace and quiet.")
                if not answer.done():
                    answer.set_result({"id": shown["id"], "ok": True, "reply": shown["text"], **self._look(), "asks": False, "scene": ""})
                self._set_busy(not self._inbox.empty())
                continue
            self.react("thinking", "…", 600)
            try:
                got = await asyncio.to_thread(self.brain.answer, {**message, "home": may_use_home()}, self.now())
            except BrainError as exc:
                log.warning("brain: %s", exc)
                shown = self.say("notice", exc.tell)
                self.react("confused", "brain not found")
            except Exception:
                log.exception("could not answer")
                shown = self.say("notice", "Something went wrong in my head. Try saying that another way.")
                self.react("confused", "ouch")
            else:
                shown = self.say("buddy", got["reply"], got.get("asks", False))
                if got.get("scene"):
                    self.broadcast("scene", got["scene"])
                if got["thought"]:
                    self.broadcast("thought", self.store.add_thought(got["thought"]))
                self.react(got["face"], got["thought"])
                self._changed()
            if not answer.done():
                answer.set_result({"id": shown["id"], "ok": shown["who"] == "buddy", "reply": shown["text"], **self._look(), "asks": shown.get("asks", False),
                                   "scene": self.brain.scene if shown["who"] == "buddy" else ""})
            self._set_busy(not self._inbox.empty())

    def _look(self) -> dict:
        return {"face": self.face["face"], "thought": self.face["caption"]}

    def ring(self, now: datetime) -> None:
        due = [r for r in self.store.reminders() if r["due"] <= now.timestamp()]
        for r in due:
            # Move or remove it first: a crash after this can't make it ring forever.
            was = datetime.fromtimestamp(r["due"], now.tzinfo)
            if r["repeat"]:
                self.store.move_reminder(r["id"], int(next_repeat(was, r["repeat"], now).timestamp()))
            else:
                self.store.delete("reminders", r["id"])
            text = "⏰ Time's up!" if r["text"] == "timer" else f"⏰ Reminder: {r['text']}"
            if (now - was).total_seconds() > 120:
                text += f" (this was due {was:%A} at {was.strftime('%I:%M %p').lstrip('0')}, but I was switched off)"
            self.say("alarm", text)
            self.broadcast("scene", "alarm")
            self.ringing = "Time's up!" if r["text"] == "timer" else r["text"]
            self.react("excited", self.ringing)
        if due:
            self.broadcast("ringing", self.ringing)
            self._changed()

    def rest(self, now: datetime) -> None:
        """Back to the resting face, with the next reminder underneath."""
        if self._busy or time.monotonic() < self._linger_until:
            return
        if self.ringing:
            return self.show("excited", self.ringing)  # again, if something else was said meanwhile
        upcoming = self.store.reminders()
        caption = ""
        if upcoming and upcoming[0]["due"] - now.timestamp() < 86400:
            caption = f"{upcoming[0]['text']} {say_when(datetime.fromtimestamp(upcoming[0]['due'], now.tzinfo), now)}"
        self.show("sleepy" if now.hour >= 22 or now.hour < 7 else "content", caption)


class Hub:
    """Everyone's boBs, and what they share: the accounts, the web server, the voice and the ears."""

    def __init__(self, store: Store, make_brain: Callable[[Store], Brain], *, mind: Mind, weather: Weather, name: str, voice: "voices.Voices | None" = None,
                 ears: "hearing.Ears | None" = None, wake: "waking.Wake | None" = None, seerr: Seerr | None = None, domains: tuple[str, ...] = ()) -> None:
        self.accounts = Accounts(store)
        self.floor, self.fleet = Floor(), Fleet(store)
        self.boxes: set = set()  # the desk boxes connected now
        self._batteries: dict[int, tuple[deque[int], int]] = {}  # by key: the last few millivolts, and when
        self.mind, self.weather, self.voice, self.ears, self.wake = mind, weather, voice, ears, wake
        self.seerr, self.mail = seerr or Seerr(store), Mail(store, name)
        self.guard = Guard(store)
        self.signin = SignIn(store, self.accounts, self.mail, name)
        self.web = Web(self, name=name, domains=domains)
        self._store, self._make_brain = store, make_brain
        self._buddies: dict[int, tuple[Buddy, asyncio.Task]] = {}

    def buddy(self, user: int) -> Buddy:
        if user not in self._buddies:
            view = self._store.view(user)
            buddy = Buddy(view, self._make_brain(view), lambda event, data: self.web.broadcast(user, event, data))
            self._buddies[user] = buddy, asyncio.create_task(buddy.talk())
        return self._buddies[user][0]

    def forget(self, user: int) -> None:
        """Someone was removed."""
        if user in self._buddies:
            self._buddies.pop(user)[1].cancel()
        self.changed(user)

    def set_home(self, who: Who, address: str, token: str, protect: str) -> None:
        """Connect someone's own Home Assistant, once it's known to work. Slow, so run it beside the event loop."""
        if not who.can("home"):
            raise Refused(403, "You can't use Home Assistant. Ask an admin to allow it.")
        store = self._store.view(who.user)
        url, old = tidy_address(address), store.home()
        if url is None:
            raise Refused(400, "That doesn't look like an address. Try something like http://192.168.1.20:8123")
        token = re.sub(r"^bearer\s+", "", token.strip(), flags=re.I)
        protect = ", ".join(protected(protect))
        if len(protect) > 1000:
            raise Refused(400, "That's too many protected devices.")
        if token or old is None or old["url"] != url:
            if not token:  # a saved token is never sent to a new address
                raise Refused(400, "Paste a token for this address too.")
            if not re.fullmatch(r"[\x21-\x7e]{1,2000}", token):
                raise Refused(400, "That doesn't look like a token. Copy the whole thing, with no spaces.")
            problem = Home(url, token, timeout=8).problem()
            if problem:
                raise Refused(400, problem + " Nothing was changed.")
        store.set_home(url, token or old["token"], protect)

    def forget_home(self, who: Who) -> None:
        self._store.view(who.user).set_home("", "", "")

    def use_home(self, user: int) -> None:
        """Their Home Assistant changed: use the new one from their next message."""
        self.buddy(user).brain.connect(connected(self._store.view(user)))

    # How each person likes boB. Used from the next message on, on all their pages and devices.

    def set_timezone(self, who: Who, zone: str, only_if_unset: bool) -> None:
        store = self._store.view(who.user)
        if zone not in zoneinfo.available_timezones():
            raise Refused(400, "I don't know that time zone.")
        if not (only_if_unset and store.setting("timezone")):
            store.set_setting("timezone", zone)

    def set_voice(self, who: Who, voice: str, speed: str) -> None:
        if self.voice is None or voice not in self.voice.labels() or speed not in voices.SPEEDS:
            raise Refused(400, "I don't have that voice.")
        store = self._store.view(who.user)
        store.set_setting("voice", voice)
        store.set_setting("speed", speed)

    def set_weather(self, who: Who, zip_code: str, on: bool, key: str) -> None:
        """Slow, so run it beside the event loop."""
        if key.strip() and not who.admin:
            raise Refused(403, "Only an admin can change the key.")
        self.weather.save(self._store.view(who.user), zip_code, on, key)

    def ai(self, who: Who) -> dict:
        """What Settings may show: an admin gets everything but the key, anyone else only their own choice."""
        if who.admin:
            return self.mind.about()
        owner = next((p["name"] for p in self.accounts.people() if p["admin"]))
        return {**self.mind.choice(self._store.view(who.user)), "owner": owner}

    def choose_ai(self, who: Who, provider: str) -> None:
        self.mind.choose(self._store.view(who.user), provider)

    def now_admin(self, user: int) -> None:
        """Admins pick the default itself, so a choice from before would only confuse."""
        self._store.view(user).set_setting("ai_choice", "")

    def links(self, who: Who) -> dict | None:
        """The servers an admin connected, without their keys and passwords. Nobody else hears where they are."""
        return {"seerr": self.seerr.about(), "mail": self.mail.about()} if who.admin else None

    def tell_admins(self, text: str) -> None:
        for person in self.accounts.people():
            if person["admin"]:
                self.buddy(person["id"]).say("notice", text)

    def people(self) -> list[dict]:
        """For an admin's Settings."""
        return [{**p, "email": self.signin.address(p["id"]), "confirmed": self.signin.confirmed(p["id"])} for p in self.accounts.people()]

    async def try_voice(self, voice: str, speed: str) -> bytes | None:
        if self.voice is None or voice not in self.voice.labels() or speed not in voices.SPEEDS:
            return None
        return await asyncio.to_thread(self.voice.say, "Hi, I'm Bob. This is how I'd sound.", voice, speed)

    def set_personality(self, who: Who, data: dict) -> None:
        style = personality.checked(data)
        if style is None:
            raise Refused(400, f"That doesn't work. Pick up to {personality.MAX_TRAITS} traits, and keep your own words under {personality.MAX_OWN} letters.")
        self._store.view(who.user).set_setting("personality", json.dumps(style))

    def likes(self, who: Who) -> dict:
        """All of that, and what there is to pick from, for the settings page."""
        store = self._store.view(who.user)
        label = lambda known: {k: v[0] for k, v in known.items()}
        voice = store.setting("voice")
        return {
            "timezone": store.zone().key, "weather": self.weather.about(store),
            "voice": None if self.voice is None else {
                "now": voice if voice in self.voice.labels() else self.voice.default, "speed": store.setting("speed") or "1",
                "all": self.voice.labels(), "speeds": list(voices.SPEEDS.items())},
            "personality": {"now": personality.read(store.setting("personality")), "characters": label(personality.CHARACTERS),
                            "traits": label(personality.TRAITS), "lengths": label(personality.LENGTHS),
                            "most": personality.MAX_TRAITS, "own": personality.MAX_OWN}}

    def home(self, who: Who) -> dict | None:
        """What the settings page may know. Not the token."""
        got = self._store.view(who.user).home()
        return {"url": got["url"], "protect": got["protect"]} if got else None

    def changed(self, user: int) -> None:
        """Someone's access changed: their open pages and devices check whether they may stay."""
        self.web.broadcast(user, "account", {})

    # --- what the web server asks for ---

    def abilities(self) -> dict:
        return {"voice": self.voice is not None, "ears": self.ears is not None, "wake": self.wake is not None and self.ears is not None}

    def snapshot(self, who: Who) -> dict:
        got = {**self.buddy(who.user).snapshot(), **self.abilities()}
        return {k: got[k] for k in ("busy", "face", "ringing", "voice", "ears", "wake")} if who.device else {
            **got, "wants_email": self.mail.on() and not self.signin.confirmed(who.user)}

    def upcoming(self, who: Who) -> dict:
        """For the Android app, which has to ring by itself when it isn't open."""
        store = self._store.view(who.user)
        return {"user": who.user, "reminders": store.reminders()[:100], "news": store.news(int(time.time()) - 86400)[-10:]}

    def receive(self, who: Who, text: str, unsure: bool) -> asyncio.Future | None:
        def may_use_home() -> bool:  # asked when boB gets to the message, not when it was sent
            now = self.accounts.fresh(who)
            return now is not None and now.can("home")
        return self.buddy(who.user).receive(text, unsure, may_use_home, self._levels(who))

    # --- the desk boxes' batteries ---

    def measured(self, who: Who, millivolts: int) -> None:
        readings, _ = self._batteries.get(who.key, (deque(maxlen=5), 0))
        readings.append(millivolts)
        self._batteries[who.key] = readings, int(time.time())
        self.tell_box(who.key)

    def battery(self, key: int) -> dict | None:
        """What a box last said, or None if it never did."""
        if key not in self._batteries:
            return None
        readings, at = self._batteries[key]
        middle = statistics.median(readings)  # talking makes the voltage dip for a moment
        return {"percent": battery.percent(middle), "volts": round(middle / 1000, 2), "at": at, "on": any(b.key == key for b in self.boxes)}

    # --- the desk boxes themselves ---

    def boxes_known(self) -> list[dict]:
        """What Settings shows of every box. "update" says how it stands with this server's version:
        "" has it, usb: too old for Wi-Fi, none: no program for this kind, ready: not sent yet, queued: sent, but it's off,
        asking: the question is on its screen, pushing: it will by itself, as soon as it can, updating."""
        live = {b.key: b for b in self.boxes}
        out = []
        for row in self.fleet.boxes():
            box = live.get(row["id"])
            sent = self.fleet.sent(row["id"])
            update = ("" if row["version"] == VERSION else "usb" if not row["wifi"] else "none" if not firmware.exists(row["model"])
                      else "updating" if box and box.updating else "ready" if not sent
                      else "pushing" if can_push(row["version"]) and self.fleet.pushed(row["id"]) else "asking" if box else "queued")
            out.append({"id": row["id"], "user": row["user"], "owner": row["owner"], "name": row["name"], "version": row["version"],
                        "model": firmware.MODELS.get(row["model"], row["model"] or "Unknown kind"), "on": box is not None,
                        "battery": self.battery(row["id"]), "update": update, "pushes": can_push(row["version"]), "idle": row["idle"], "bright": row["bright"],
                        "moon": bool(row["moon"]), "asleep": bool(row["asleep"]) and box is None, "sleeps": box is not None and box.sleeps, "volume": box and box.volume})
        return out

    def tell_box(self, key: int) -> None:
        """Something about a box changed: show it to whoever's it is, and to the admins."""
        got = next((b for b in self.boxes_known() if b["id"] == key), None)
        if got:
            for user in {got["user"], *(p["id"] for p in self.accounts.people() if p["admin"])}:
                self.web.broadcast(user, "box", got)

    async def set_light(self, who: Who, key: int, idle: str, bright: int, moon: bool | None = None) -> None:
        """How bright one of someone's own boxes is, what its screen does when nobody needs it, and whether it shows the sleep button."""
        if not any(b["id"] == key and b["user"] == who.user for b in self.fleet.boxes()):
            raise Refused(404, "I don't know that box.")
        if idle not in IDLE or bright not in BRIGHT:
            raise Refused(400, "Pick one from the list.")
        self.fleet.set_light(key, idle, bright, self.fleet.light(key)["moon"] if moon is None else moon)
        for box in [b for b in self.boxes if b.key == key]:
            try:
                await box.light(show=True)
            except OSError:
                pass  # it gets this when it's back
        self.tell_box(key)

    def rename_box(self, who: Who, key: int, name: str) -> None:
        """Or any other device."""
        self.accounts.rename_key(who, key, name)
        self.changed(who.user)
        self.tell_box(key)

    async def set_volume(self, who: Who, key: int, percent: int) -> None:
        """Of one of someone's own boxes. It has to be on."""
        if not any(b["id"] == key and b["user"] == who.user for b in self.fleet.boxes()):
            raise Refused(404, "I don't know that box.")
        if not 0 <= percent <= 100:
            raise Refused(400, "Pick something from 0 to 100.")
        box = next((b for b in self.boxes if b.key == key), None)
        if box is None:
            raise Refused(409, "That box is off, asleep or out of reach.")
        if box.volume is None:
            raise Refused(409, "That box needs its update first.")
        try:
            await box.set_volume(percent)
        except OSError:
            raise Refused(409, "That box just went out of reach.") from None
        self.tell_box(key)

    async def sleep_box(self, who: Who, key: int) -> None:
        """Until someone touches it. It says when it's going: see box.py."""
        if not any(b["id"] == key and b["user"] == who.user for b in self.fleet.boxes()):
            raise Refused(404, "I don't know that box.")
        box = next((b for b in self.boxes if b.key == key), None)
        if box is None:
            raise Refused(409, "That box is off, asleep or out of reach.")
        if box.updating:
            raise Refused(409, "It's updating. Try again in a minute.")
        if not box.sleeps:
            raise Refused(409, "That box needs its update first.")
        try:
            await box.sleep()
        except OSError:
            raise Refused(409, "That box just went out of reach.") from None

    async def send_update(self, who: Who, key: int | None, now: bool = False) -> None:
        """Let one box, or with None every box, have this server's version. Each asks on its screen first, or with `now` just does it."""
        if not who.admin:
            raise Refused(403, "Only an admin can do that.")
        box = next((b for b in self.fleet.boxes() if b["id"] == key), None)
        if key is not None and box is None:
            raise Refused(404, "I don't know that box.")
        if now and box and not can_push(box["version"]):
            raise Refused(409, "That box still needs a tap on its screen for this one.")
        (self.fleet.push if now else self.fleet.send)(key)
        for box in list(self.boxes):
            try:
                await box.offer()
            except OSError:
                pass  # it just went away, and will be asked when it's back

    def _levels(self, who: Who) -> list[dict]:
        return [{"name": k["name"], "here": k["id"] == who.key, **got} for k in self.accounts.keys(who) if (got := self.battery(k["id"]))]

    async def speak(self, who: Who, message_id: int, part: int) -> tuple[bytes, int] | None:
        """One sentence of a message as a WAV, and how many sentences there are."""
        buddy = self.buddy(who.user)
        message = buddy.store.message(message_id)
        if self.voice is None or message is None or message["who"] == "me":
            return None
        sentences = voices.parts(message["text"])
        if part >= len(sentences):
            return None
        sound = await asyncio.to_thread(self.voice.say, sentences[part], buddy.store.setting("voice"), buddy.store.setting("speed"))
        with wave.open(io.BytesIO(sound)) as f:
            buddy.spoke(message_id, part, f.getnframes() / f.getframerate())
        return sound, len(sentences)

    async def listen(self, samples: bytes) -> tuple[str, bool] | None:
        """The words in a recording. The page then sends them like any typed message."""
        if self.ears is None:
            return None
        return await asyncio.to_thread(self.ears.hear, samples)

    # --- running ---

    async def tick(self) -> None:
        while True:
            for buddy, _ in list(self._buddies.values()):
                try:
                    buddy.ring(buddy.now())
                    buddy.rest(buddy.now())
                except Exception:
                    log.exception("tick failed")
            await asyncio.sleep(1)

    async def look_for_models(self) -> None:
        while True:
            try:
                await asyncio.to_thread(self.mind.look)  # only really looks once a day
            except Exception:
                log.exception("looking for models failed")
            await asyncio.sleep(3600)

    async def look_for_movies(self) -> None:
        while True:
            await asyncio.sleep(300)
            try:
                known = {p["id"] for p in self.accounts.people()}
                for user, text in await asyncio.to_thread(self.seerr.arrived):
                    if user in known:
                        self.buddy(user).tell(text)
            except SeerrError as exc:
                log.info("movies: %s", exc)
            except Exception:
                log.exception("looking for movies failed")

    async def run(self, host: str, port: int) -> None:
        for person in self.accounts.people():
            self.buddy(person["id"])  # so reminders ring even before they open the page
        threading.Thread(target=_check_homes, args=(self._store, self.accounts.people()), daemon=True).start()
        server = await asyncio.start_server(self.web.handle, host, port, limit=16 * 1024)
        log.info("version %s, chat page on port %d", VERSION, port)
        if self.accounts.setup_code:
            log.warning("no accounts yet. Open the page and make yours with this setup code: %s", self.accounts.setup_code)
        async with server:
            looking = [asyncio.create_task(job) for job in (self.look_for_models(), self.look_for_movies())]  # kept, or they could be thrown away
            try:
                await self.tick()
            finally:
                for job in looking:
                    job.cancel()


def _reset_password(store: Store, name: str) -> None:
    accounts = Accounts(store)
    user = accounts.find(name)
    if user is None:
        sys.exit(f"Nobody is called {name}. There are: {', '.join(p['name'] for p in accounts.people()) or 'no accounts yet'}")
    password = getpass.getpass("New password: ")
    if getpass.getpass("Again: ") != password:
        sys.exit("Those don't match. Nothing changed.")
    try:
        accounts.set_password(user, password)
    except Refused as exc:
        sys.exit(exc.message)
    print("Done. They're signed out everywhere, and can sign in with the new password.")


def _check_homes(store: Store, people: list[dict]) -> None:
    for person in people:
        home = connected(store.view(person["id"]))
        if home:
            problem = home.problem()
            log.log(logging.WARNING if problem else logging.INFO, "%s's Home Assistant: %s", person["name"], problem or "connected")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    env = os.environ
    data = Path(env.get("BUDDY_DATA", "data"))
    data.mkdir(mode=0o700, parents=True, exist_ok=True)
    store = Store(data / "buddy.db")
    if len(sys.argv) == 3 and sys.argv[1] == "reset-password":
        return _reset_password(store, sys.argv[2])
    if sys.argv[1:] == ["codes-off"]:
        SignIn(store, Accounts(store), Mail(store, _NAME), _NAME).turn_off()
        return print("Done. Nobody needs a code from their email any more. Switch it on again in Settings.")
    mind = Mind(store, env.get("OLLAMA_URL", "http://127.0.0.1:11434"), env.get("OLLAMA_MODEL", "qwen2.5:3b"))
    weather, seerr = Weather(store), Seerr(store)
    hub = Hub(store, lambda view: Brain(view, mind, name=_NAME, home=connected(view), weather=weather, seerr=seerr), mind=mind, weather=weather, name=_NAME, voice=voices.load("voices", env.get("BUDDY_DEFAULT_VOICE", "").strip() or "en_US-ryan-medium"),
              ears=hearing.load("ears"), wake=waking.load("wake"), seerr=seerr,
              domains=tuple(d.strip(" .") for d in env.get("BUDDY_DOMAINS", "").lower().split(",") if d.strip(" .")))
    asyncio.run(hub.run("0.0.0.0", _PORT))
