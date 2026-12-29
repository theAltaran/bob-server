"""Ties it together: messages in, replies and faces out, reminders on time."""

import asyncio
import logging
import os
import threading
import time
from datetime import datetime
from pathlib import Path

from buddy import ears as hearing
from buddy import voice as voices
from buddy import wake as waking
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
    def __init__(self, store: Store, brain: Brain, *, name: str, voice: "voices.Voice | None" = None,
                 ears: "hearing.Ears | None" = None,
                 wake: "waking.Wake | None" = None, domains: tuple[str, ...] = ()) -> None:
        self.store, self.brain, self.voice, self.ears, self.wake = store, brain, voice, ears, wake
        self.face = {"face": "content", "caption": ""}  # the page draws it
        self.web = Web(name=name, snapshot=self.snapshot, on_message=self.receive, on_delete=self.delete,
                       on_voice=self.speak, on_listen=self.listen,
                       on_wake=lambda: self.wake.listener() if self.wake else None, domains=domains)
        self._inbox: asyncio.Queue[dict] = asyncio.Queue(maxsize=10)
        self._busy = False
        self._linger_until = 0.0

    # --- what the page sees ---

    def state(self) -> dict:
        return {"facts": self.store.facts(), "reminders": self.store.reminders(), "items": self.store.items()}

    def snapshot(self) -> dict:
        return {"history": self.store.messages(_HISTORY), "thoughts": self.store.thoughts(60), "state": self.state(),
                "busy": self._busy, "face": self.face,
                "voice": self.voice is not None, "ears": self.ears is not None, "wake": self.wake is not None and self.ears is not None}

    def receive(self, text: str, unsure: bool = False) -> bool:
        if self._inbox.full():
            return False
        self._inbox.put_nowait({**self.say("me", text), "unsure": unsure})
        self._set_busy(True)
        return True

    def delete(self, table: str, row_id: int) -> None:
        self.store.delete(table, row_id)
        self.web.broadcast("state", self.state())

    async def speak(self, message_id: int, part: int) -> tuple[bytes, int] | None:
        """One sentence of a message as a WAV, and how many sentences there are."""
        message = self.store.message(message_id)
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

    def say(self, who: str, text: str) -> dict:
        message = self.store.add_message(who, text)
        self.web.broadcast("msg", message)
        return message

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.web.broadcast("busy", busy)

    def show(self, face: str, caption: str = "") -> None:
        new = {"face": face, "caption": caption}
        if new != self.face:
            self.face = new
            self.web.broadcast("face", new)

    def react(self, face: str, caption: str, linger: float = _LINGER) -> None:
        self._linger_until = time.monotonic() + linger
        self.show(face, caption)

    # --- the loops ---

    async def talk(self) -> None:
        while True:
            message = await self._inbox.get()
            self.react("thinking", "…", 600)
            try:
                got = await asyncio.to_thread(self.brain.answer, message, datetime.now())
            except BrainError as exc:
                log.warning("brain: %s", exc)
                self.say("notice", "I can't reach my brain right now. Is Ollama running? Try me again in a minute.")
                self.react("confused", "brain not found")
            except Exception:
                log.exception("could not answer")
                self.say("notice", "Something went wrong in my head. Try saying that another way.")
                self.react("confused", "ouch")
            else:
                self.say("buddy", got["reply"])
                if got.get("scene"):
                    self.web.broadcast("scene", got["scene"])
                if got["thought"]:
                    self.web.broadcast("thought", self.store.add_thought(got["thought"]))
                self.react(got["face"], got["thought"])
                self.web.broadcast("state", self.state())
            self._set_busy(not self._inbox.empty())

    async def tick(self) -> None:
        while True:
            try:
                self.ring(datetime.now())
                self.rest(datetime.now())
            except Exception:
                log.exception("tick failed")
            await asyncio.sleep(1)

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
            self.web.broadcast("scene", "alarm")
            self.react("excited", "Time's up!" if r["text"] == "timer" else r["text"], _ALARM_LINGER)
        if due:
            self.web.broadcast("state", self.state())

    def rest(self, now: datetime) -> None:
        """Back to the resting face, with the next reminder underneath."""
        if self._busy or time.monotonic() < self._linger_until:
            return
        upcoming = self.store.reminders()
        caption = ""
        if upcoming and upcoming[0]["due"] - now.timestamp() < 86400:
            caption = f"{upcoming[0]['text']} {say_when(datetime.fromtimestamp(upcoming[0]['due']), now)}"
        self.show("sleepy" if now.hour >= 22 or now.hour < 7 else "content", caption)

    async def run(self, host: str, port: int) -> None:
        server = await asyncio.start_server(self.web.handle, host, port, limit=16 * 1024)
        log.info("chat page on port %d", port)
        async with server, asyncio.TaskGroup() as tasks:
            for loop in (self.talk, self.tick):
                tasks.create_task(loop())


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    env = os.environ
    data = Path(env.get("BUDDY_DATA", "data"))
    data.mkdir(mode=0o700, parents=True, exist_ok=True)
    name = env.get("BUDDY_NAME", "boB").strip() or "boB"
    store = Store(data / "buddy.db")
    url, token = env.get("HA_URL", "").strip(), env.get("HA_TOKEN", "").strip()
    protect = tuple(p.strip() for p in env.get("HA_PROTECT", "").split(",") if p.strip())
    home = Home(url, token, protect=protect) if url and token else None
    if home:
        threading.Thread(target=home.check, daemon=True).start()
    brain = Brain(store, url=env.get("OLLAMA_URL", "http://127.0.0.1:11434"), model=env.get("OLLAMA_MODEL", "qwen2.5:3b"), name=name, home=home)
    buddy = Buddy(store, brain, name=name,
                  voice=voices.load(env.get("BUDDY_VOICES", "voices"), env.get("BUDDY_VOICE", "en_US-ryan-medium").strip()),
                  ears=hearing.load(env.get("BUDDY_EARS", "ears").strip()),
                  wake=waking.load(env.get("BUDDY_WAKE", "wake").strip()),
                  domains=tuple(d.strip(" .") for d in env.get("BUDDY_DOMAINS", "").lower().split(",") if d.strip(" .")))
    asyncio.run(buddy.run(env.get("BUDDY_HOST", "0.0.0.0"), int(env.get("BUDDY_PORT", "8090"))))
