"""Ties it together: messages in, replies and faces out, reminders on time."""

import asyncio
import getpass
import logging
import os
import sys
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from buddy import ears as hearing
from buddy import voice as voices
from buddy import wake as waking
from buddy.accounts import Accounts, Refused, Who
from buddy.brain import Brain, BrainError
from buddy.home import Home
from buddy.store import Store
from buddy.web import Web
from buddy.when import next_repeat, say_when

log = logging.getLogger("buddy")

_LINGER = 60  # seconds a reaction stays up before the resting face returns
_ALARM_LINGER = 300
_HISTORY = 200


class Buddy:
    """One person's boB: their chat, memory, reminders and lists, and the mood he's in with them."""

    def __init__(self, store: Store, brain: Brain, broadcast: Callable[[str, object], None]) -> None:
        self.store, self.brain, self.broadcast = store, brain, broadcast
        self.face = {"face": "content", "caption": ""}  # the page draws it
        self._inbox: asyncio.Queue[tuple[dict, Callable[[], bool], asyncio.Future]] = asyncio.Queue(maxsize=10)
        self._busy = False
        self._linger_until = 0.0

    # --- what the page sees ---

    def state(self) -> dict:
        return {"facts": self.store.facts(), "reminders": self.store.reminders(), "items": self.store.items()}

    def snapshot(self) -> dict:
        return {"history": self.store.messages(_HISTORY), "thoughts": self.store.thoughts(60), "state": self.state(),
                "busy": self._busy, "face": self.face}

    def receive(self, text: str, unsure: bool, may_use_home: Callable[[], bool]) -> asyncio.Future | None:
        """Queue a message. The result is the answer; None means the queue is full."""
        if self._inbox.full():
            return None
        answer = asyncio.get_running_loop().create_future()
        self._inbox.put_nowait(({**self.say("me", text), "unsure": unsure}, may_use_home, answer))
        self._set_busy(True)
        return answer

    def delete(self, table: str, row_id: int) -> None:
        self.store.delete(table, row_id)
        self.broadcast("state", self.state())

    def say(self, who: str, text: str) -> dict:
        message = self.store.add_message(who, text)
        self.broadcast("msg", message)
        return message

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

    # --- the loops ---

    async def talk(self) -> None:
        while True:
            message, may_use_home, answer = await self._inbox.get()
            shown = None
            self.react("thinking", "…", 600)
            try:
                got = await asyncio.to_thread(self.brain.answer, {**message, "home": may_use_home()}, datetime.now())
            except BrainError as exc:
                log.warning("brain: %s", exc)
                shown = self.say("notice", "I can't reach my brain right now. Is Ollama running? Try me again in a minute.")
                self.react("confused", "brain not found")
            except Exception:
                log.exception("could not answer")
                shown = self.say("notice", "Something went wrong in my head. Try saying that another way.")
                self.react("confused", "ouch")
            else:
                shown = self.say("buddy", got["reply"])
                if got.get("scene"):
                    self.broadcast("scene", got["scene"])
                if got["thought"]:
                    self.broadcast("thought", self.store.add_thought(got["thought"]))
                self.react(got["face"], got["thought"])
                self.broadcast("state", self.state())
            if not answer.done():
                answer.set_result({"id": shown["id"], "ok": shown["who"] == "buddy", "reply": shown["text"], "face": self.face["face"],
                                   "thought": self.face["caption"], "scene": self.brain.scene if shown["who"] == "buddy" else ""})
            self._set_busy(not self._inbox.empty())

    def ring(self, now: datetime) -> None:
        due = [r for r in self.store.reminders() if r["due"] <= now.timestamp()]
        for r in due:
            # Move or remove it first: a crash after this can't make it ring forever.
            was = datetime.fromtimestamp(r["due"])
            if r["repeat"]:
                self.store.move_reminder(r["id"], int(next_repeat(was, r["repeat"], now).timestamp()))
            else:
                self.store.delete("reminders", r["id"])
            text = "⏰ Time's up!" if r["text"] == "timer" else f"⏰ Reminder: {r['text']}"
            if (now - was).total_seconds() > 120:
                text += f" (this was due {was:%A} at {was.strftime('%I:%M %p').lstrip('0')}, but I was switched off)"
            self.say("alarm", text)
            self.broadcast("scene", "alarm")
            self.react("excited", "Time's up!" if r["text"] == "timer" else r["text"], _ALARM_LINGER)
        if due:
            self.broadcast("state", self.state())

    def rest(self, now: datetime) -> None:
        """Back to the resting face, with the next reminder underneath."""
        if self._busy or time.monotonic() < self._linger_until:
            return
        upcoming = self.store.reminders()
        caption = ""
        if upcoming and upcoming[0]["due"] - now.timestamp() < 86400:
            caption = f"{upcoming[0]['text']} {say_when(datetime.fromtimestamp(upcoming[0]['due']), now)}"
        self.show("sleepy" if now.hour >= 22 or now.hour < 7 else "content", caption)


class Hub:
    """Everyone's boBs, and what they share: the accounts, the web server, the voice and the ears."""

    def __init__(self, store: Store, make_brain: Callable[[Store], Brain], *, name: str, voice: "voices.Voice | None" = None,
                 ears: "hearing.Ears | None" = None, wake: "waking.Wake | None" = None, domains: tuple[str, ...] = ()) -> None:
        self.accounts = Accounts(store)
        self.voice, self.ears, self.wake = voice, ears, wake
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

    def changed(self, user: int) -> None:
        """Someone's access changed: their open pages and devices check whether they may stay."""
        self.web.broadcast(user, "account", {})

    # --- what the web server asks for ---

    def abilities(self) -> dict:
        return {"voice": self.voice is not None, "ears": self.ears is not None, "wake": self.wake is not None and self.ears is not None}

    def snapshot(self, who: Who) -> dict:
        got = {**self.buddy(who.user).snapshot(), **self.abilities()}
        return {k: got[k] for k in ("busy", "face", "voice", "ears", "wake")} if who.device else got

    def receive(self, who: Who, text: str, unsure: bool) -> asyncio.Future | None:
        def may_use_home() -> bool:  # asked when boB gets to the message, not when it was sent
            now = self.accounts.fresh(who)
            return now is not None and now.can("home")
        return self.buddy(who.user).receive(text, unsure, may_use_home)

    async def speak(self, who: Who, message_id: int, part: int) -> tuple[bytes, int] | None:
        """One sentence of a message as a WAV, and how many sentences there are."""
        message = self.buddy(who.user).store.message(message_id)
        if self.voice is None or message is None or message["who"] == "me":
            return None
        sentences = voices.parts(message["text"])
        if part >= len(sentences):
            return None
        return await asyncio.to_thread(self.voice.say, sentences[part]), len(sentences)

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
                    buddy.ring(datetime.now())
                    buddy.rest(datetime.now())
                except Exception:
                    log.exception("tick failed")
            await asyncio.sleep(1)

    async def run(self, host: str, port: int) -> None:
        for person in self.accounts.people():
            self.buddy(person["id"])  # so reminders ring even before they open the page
        server = await asyncio.start_server(self.web.handle, host, port, limit=16 * 1024)
        log.info("chat page on port %d", port)
        if self.accounts.setup_code:
            log.warning("no accounts yet. Open the page and make yours with this setup code: %s", self.accounts.setup_code)
        async with server:
            await self.tick()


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


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    env = os.environ
    data = Path(env.get("BUDDY_DATA", "data"))
    data.mkdir(mode=0o700, parents=True, exist_ok=True)
    name = env.get("BUDDY_NAME", "boB").strip() or "boB"
    store = Store(data / "buddy.db")
    if len(sys.argv) == 3 and sys.argv[1] == "reset-password":
        return _reset_password(store, sys.argv[2])
    url, token = env.get("HA_URL", "").strip(), env.get("HA_TOKEN", "").strip()
    protect = tuple(p.strip() for p in env.get("HA_PROTECT", "").split(",") if p.strip())
    home = Home(url, token, protect=protect) if url and token else None
    if home:
        threading.Thread(target=home.check, daemon=True).start()
    make_brain = lambda view: Brain(view, url=env.get("OLLAMA_URL", "http://127.0.0.1:11434"), model=env.get("OLLAMA_MODEL", "qwen2.5:3b"), name=name, home=home)
    hub = Hub(store, make_brain, name=name,
              voice=voices.load(env.get("BUDDY_VOICES", "voices"), env.get("BUDDY_VOICE", "en_US-ryan-medium").strip()),
              ears=hearing.load(env.get("BUDDY_EARS", "ears").strip()),
              wake=waking.load(env.get("BUDDY_WAKE", "wake").strip()),
              domains=tuple(d.strip(" .") for d in env.get("BUDDY_DOMAINS", "").lower().split(",") if d.strip(" .")))
    asyncio.run(hub.run(env.get("BUDDY_HOST", "0.0.0.0"), int(env.get("BUDDY_PORT", "8090"))))
