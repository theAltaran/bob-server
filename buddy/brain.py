"""The brain: a language model (see mind.py) behind two narrow, schema-checked calls.

1. `understand`: what does this message ask for, and does it state anything worth remembering?
2. `chat`: an ordinary reply, with a separate private thought and a face.

Requests (reminders, lists, forgetting) are carried out and confirmed by code, so the buddy
never claims to have done something it didn't.
"""

import json
import re
import time
from datetime import datetime

from buddy import battery, briefing, films, personality
from buddy.home import Home, is_order, is_rule, needs_asking, request_in, scene_for, seen, worth_rephrasing
from buddy.mind import BrainError, Mind
from buddy.seerr import Seerr, SeerrError
from buddy.store import Store, best_match, words
from buddy.weather import Weather, WeatherError, about_weather
from buddy.when import parse_repeat, parse_when, say_when

FACES = ["happy", "excited", "curious", "content", "sleepy", "grumpy", "confused"]
INTENTS = ["chat", "add_reminder", "show_reminders", "cancel_reminder", "add_to_list", "show_list", "remove_from_list",
           "forget", "show_memory"]

_UNDERSTAND_SCHEMA = {
    "type": "object",
    "properties": {
        "intent": {"type": "string", "enum": INTENTS},
        "subject": {"type": "string"},
        "items": {"type": "array", "items": {"type": "string"}, "maxItems": 12},
        "list": {"type": "string"},
        "facts": {"type": "array", "items": {"type": "string"}, "maxItems": 3},
    },
    "required": ["intent", "subject", "items", "list", "facts"],
}
_CHAT_SCHEMA = {
    "type": "object",
    "properties": {
        "thought": {"type": "string"},
        "reply": {"type": "string"},
        "face": {"type": "string", "enum": FACES},
    },
    "required": ["thought", "reply", "face"],
}

_UNDERSTAND = """Read one message from the user to their desk assistant and fill in the JSON.
intent:
- add_reminder: wants to be reminded, or a timer or alarm. subject = what to be reminded about, without the time.
- show_reminders / cancel_reminder: asks about, or cancels, reminders. subject = which one.
- add_to_list / show_list / remove_from_list: shopping, to-do or other lists. list = its name, items = the things. "I bought X" or "X is done" is remove_from_list.
- forget: asks you to forget something you know about them. subject = what.
- show_memory: asks what you know or remember about them in general.
- chat: everything else, including questions and statements.
facts: lasting things the user states about themselves, their people, pets, home or preferences, each a short sentence starting with "The user". Empty for questions, requests, greetings and passing moods."""

#: A message about right now is a mood, not a lasting fact.
_PASSING = re.compile(r"\b(today|tonight|right now|at the moment|this (morning|afternoon|evening|week)|feel(ing)?|kinda|so (tired|bored|hungry|stressed))\b", re.I)

_QUESTION = re.compile(r"\s*(what|who|when|where|why|how|do|does|did|can|is|are)\b", re.I)
_REMEMBER = re.compile(r"\bremember\b", re.I)
_RECALL = re.compile(r"\b(do|did|does|don['’]t|didn['’]t) (you|u) (even |still |not )?remember\b", re.I)
_NAME = re.compile(r"\bmy name(?:['’]s| is) ((?-i:[^\W\d_][\w'’-]*(?: [A-Z][\w'’-]*)*))", re.I)
_NOT_NAMES = set("not the a an in on what still also hard easy spelled pronounced".split())


def _statements(text: str) -> str:
    """The sentences that tell us something lasting. "My name is Alt. What's yours?" is half statement, half question."""
    keep = []
    for sentence in re.findall(r"[^.!?\n]+[.!?]*", text):
        question = "?" in sentence or _QUESTION.match(sentence)
        asked_to = _REMEMBER.search(sentence) and not _RECALL.search(sentence)
        if asked_to or not (question or _PASSING.search(sentence)):
            keep.append(sentence.strip())
    return "\n".join(keep)


_EXAMPLES = [
    ("remind me to call mom tomorrow at 5", {"intent": "add_reminder", "subject": "call mom", "items": [], "list": "", "facts": []}),
    ("hey my name is Sam and I have two cats", {"intent": "chat", "subject": "", "items": [], "list": "", "facts": ["The user's name is Sam", "The user has two cats"]}),
    ("put milk and eggs on the shopping list", {"intent": "add_to_list", "subject": "", "items": ["milk", "eggs"], "list": "shopping", "facts": []}),
    ("what's my cat called?", {"intent": "chat", "subject": "", "items": [], "list": "", "facts": []}),
    ("I bought the milk", {"intent": "remove_from_list", "subject": "", "items": ["milk"], "list": "shopping", "facts": []}),
    ("set a timer for 10 minutes", {"intent": "add_reminder", "subject": "timer", "items": [], "list": "", "facts": []}),
    ("hi there, I am jo", {"intent": "chat", "subject": "", "items": [], "list": "", "facts": ["The user's name is Jo"]}),
    ("I'm so tired today", {"intent": "chat", "subject": "", "items": [], "list": "", "facts": []}),
    ("remember that I'm allergic to peanuts", {"intent": "chat", "subject": "", "items": [], "list": "", "facts": ["The user is allergic to peanuts"]}),
    ("what's on my to-do list?", {"intent": "show_list", "subject": "", "items": [], "list": "to-do", "facts": []}),
]


_WEATHER = "\n- weather: asks about the weather or forecast outside, or something that depends on it, like what to wear out."
_WEATHER_EXAMPLES = [
    ("do I need a jacket tomorrow?", {"intent": "weather", "subject": "", "items": [], "list": "", "facts": []}),
    ("remind me to bring an umbrella at 8", {"intent": "add_reminder", "subject": "bring an umbrella", "items": [], "list": "", "facts": []}),
]
_FILMS = "\n- find_media: wants a movie or TV show found, requested, downloaded or added. Not for talking about one, or asking what's good."
_FILMS_EXAMPLES = [
    ("can you get Fargo for me?", {"intent": "find_media", "subject": "Fargo", "items": [], "list": "", "facts": []}),
    ("I watched a great movie last night", {"intent": "chat", "subject": "", "items": [], "list": "", "facts": []}),
]
_FOLLOW_UP = 600  # seconds after a weather answer in which "and on Friday?" is likely about it too

_REPHRASE_SCHEMA = {"type": "object", "properties": {"request": {"type": "string"}}, "required": ["request"]}
_REPHRASE = ("Rewrite the message as one plain smart-home request: \"turn on the X\", \"turn off the X\", \"set the X to N%\", "
             "\"is the X on\", \"which X are on\" or \"what is the temperature in the X\". Use the user's own device names. "
             "If the message isn't asking for something to be done or checked right now, request is empty.")
_REPHRASED = [("kill the hallway lights", "turn off the hallway lights"), ("got any lights on in here?", "which lights are on"),
              ("I like your new lamp", ""), ("it's too dark, get the porch light going", "turn on the porch light"),
              ("never touch the hall light", ""), ("I need the desk fan", "turn on the desk fan"),
              ("the garage door is broken", ""), ("bedroom temperature?", "what is the temperature in the bedroom")]
_CONTROL = set("turn switch off set is which what temperature light lights percent close open".split())
_HOUSE_ON = ("You are connected to the user's Home Assistant, but only a direct request reaches it, like \"which lights are on?\" or "
             "\"turn off the bar lamp\". This message didn't reach it, so never say you changed or checked a device, and never "
             "promise to do or avoid something with devices later. If asked for that, say you can't set rules by chatting.")
_HOUSE_OFF = "You can't control lights or devices, so never say you did."
_FILMS_ON = ("You can request movies and shows for the user's {library} library when they say something like \"find me the movie Dune\". You didn't for this "
             "message, so never say you found, requested or downloaded one, or that one is or isn't in the library.")
_FILMS_OFF = "You can't find or download movies or shows, so never say you did."
_YES = re.compile(r"\W*(yes|yeah|yep|yup|sure|ok|okay|do it|go ahead|please do|correct|that['’]s right)\b(?!.*\b(no|not|don['’]t|but)\b)", re.I)
_NO = re.compile(r"\W*(no|nope|nah|don['’]t|stop|cancel|never ?mind)\b", re.I)


_POLITELY = r"\W*(?:(?:hey|ok|okay|please|(?:can|could|would|will) you|i (?:need|want|would like)(?: you)?(?: to)?|i['’]d like(?: you)?(?: to)?|let['’]s)\W+)*"
#: "Set a reminder" and "remind me at 5" don't say what about, "set a timer" doesn't say for how long.
_BARE = re.compile(_POLITELY + r"(?:(?:make|set|create|add|start|give|have|get)(?: up)?(?: me)?\W+)?(?:(?:an?|another)\W+)?(?:new\W+)?"
                   r"(remind me|reminder|alarm|timer)\b(.*)", re.I | re.S)
_BARE_LIST = re.compile(_POLITELY + r"(?:add|put|write)\W+(?:(?:something|some things|stuff|things|a few things|items?|an item)\W+)?(?:to|on|onto|in)\W+"
                        r"(?:(?:my|the|a)\W+)?([\w -]*?)\W*list(?: please| for me)*\W*", re.I)
_FILLER = re.compile(r"\b(?:for me|please|thanks|thank you|(?:to do |of |about |for )?something)\b|[^\w:]+", re.I)
_TIME_WORDS = re.compile(
    r"(?:\s*\b(?:at|by|around|about|in|for|on|the|this|next|every|each|and|an?|half|couple|of|today|tonight|tomorrow|daily|weekly|morning|noon|lunchtime"
    r"|afternoon|evening|night|midnight|\w+day|o|clock|[ap]\s?m|[ap]|m|\d+(?::\d+)?(?:[ap]m)?|one|two|three|four|five|six|seven|eight|nine|ten|fifteen"
    r"|twenty|thirty|forty|seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|weeks?)\b)*\s*", re.I)
_DROP = re.compile(r"\W*(?:no|nope|nah|stop|cancel|never ?mind|forget it|nothing)(?:\W+(?:it|that|thanks|thank you|bob))*\W*", re.I)
_ASKS = re.compile(r"\W*(?:what|who|when|where|why|how|does|did|can you|could you|is|are)\b", re.I)  # not "do": "do the dishes" is an answer
_LEAD = re.compile(r"^\W*(?:(?:it['’]?s|it is|um|uh|please|remind me|to|about|for|add|that)\W+)*", re.I)


def _only_time(text: str) -> str | None:
    """`text` tidied up if it says nothing but a time ("" for nothing at all), or None if there is more to it."""
    rest = _FILLER.sub(" ", text).strip()
    return rest if _TIME_WORDS.fullmatch(rest) else None


def _another_day(text: str) -> bool:
    """"And on Sunday?", "what about tomorrow night?": the same question about another time."""
    rest = re.sub(r"^\W*(?:(?:and|or|what about|how about|ok|okay)\b\W*)+", "", text, flags=re.I)
    return ("?" in text or rest != text) and bool(_only_time(re.sub(r"\bweekend\b", "week", rest, flags=re.I)))


class Brain:
    def __init__(self, store: Store, mind: Mind, *, name: str, home: Home | None = None, weather: Weather | None = None, seerr: Seerr | None = None) -> None:
        self.store, self._mind, self.name = store, mind, name
        self._weather, self._weather_at = weather, -_FOLLOW_UP  # when it last came up
        self.scene = ""  # what the stick figures should act out for the last message, see show.js
        self._waiting: str | None = None  # a reminder that still needs a time
        self._asked: str | None = None  # a request with a gap in it, waiting for "what about?"
        self._link = home
        self.home: Home | None = None  # the house, while answering someone who is allowed to use it
        self._confirm: str | None = None  # something in the house, waiting for a yes
        self._seerr = seerr
        self._films = films.Films(seerr, lambda *a: self._ask(*a), store.user) if seerr else None

    def _ask(self, messages: list[dict], schema: dict, temperature: float) -> dict:
        return self._mind.ask(messages, schema, temperature, who=self.store)

    # --- call 1: what do they want? ---

    def understand(self, text: str) -> dict:
        # What this person has switched on.
        more = [("weather", _WEATHER, _WEATHER_EXAMPLES)] * self._has_weather() + [("find_media", _FILMS, _FILMS_EXAMPLES)] * self._has_films()
        intent = {"type": "string", "enum": [*INTENTS, *(name for name, _, _ in more)]}
        schema = {**_UNDERSTAND_SCHEMA, "properties": {**_UNDERSTAND_SCHEMA["properties"], "intent": intent}}
        messages = [{"role": "system", "content": _UNDERSTAND.replace("\n- chat:", "".join(line for _, line, _ in more) + "\n- chat:")}]
        for said, meant in _EXAMPLES + [e for _, _, examples in more for e in examples]:
            messages += [{"role": "user", "content": said}, {"role": "assistant", "content": json.dumps(meant)}]
        got = self._ask([*messages, {"role": "user", "content": text}], schema, 0)
        said = words(text)
        # Keep only what the user really said: small models like to fill blanks in from the examples.
        got["items"] = [i.strip() for i in got.get("items", []) if words(i) and words(i) <= said]
        told = _statements(text)
        known = words(told)
        got["facts"] = [f.strip() for f in got.get("facts", []) if
                        re.match(r"\s*the user\b", f, re.I)  # otherwise it's small talk copied out, not a fact
                        and len(words(f) & known) >= max(1, len(words(f)) // 2)]
        # A name matters too much to depend on the model noticing it.
        name = _NAME.search(told)
        if name and name[1].lower() not in _NOT_NAMES:
            got["facts"] = [f for f in got["facts"] if not re.match(r"the user's name is\b", f.replace("’", "'"), re.I)]
            got["facts"].insert(0, f"The user's name is {name[1][0].upper()}{name[1][1:]}")
        return got

    # --- call 2: talk ---

    def chat(self, text: str, now: datetime, before: int, learned: list[str] = (), weather: str = "") -> dict:
        style = personality.read(self.store.setting("personality"))
        facts = "\n".join(f"- {f['text']}" for f in self.store.facts()[-60:]) or "- nothing yet"
        system = (
            f"You are {self.name}, an assistant with a little cartoon face who lives on the user's home server and talks through a web page. {personality.manner(style)} "
            f"You are also genuinely useful. Talk like a friend: natural, {personality.LENGTHS[style['length']][1]}. Answer the "
            "question first. Don't end every reply with a question.\n"
            f"It is {now:%A, %B} {now.day}, {now.year}, {now:%I:%M %p}.\n"
            "You can chat, answer general questions, remember things, set reminders and timers, and keep lists. You "
            f"have no internet, so you can't look up {'' if self._has_weather() else 'weather, '}news or anything live, and you can't see or control the "
            f"server itself. {self._about_weather(weather)} {_HOUSE_ON if self.home else _HOUSE_OFF} {_FILMS_ON.replace("{library}", self._films.library()) if self._has_films() else _FILMS_OFF} If you don't know, say so.\n"
            f"What you know about the user you're talking to:\n{facts}\n"
            "Use these naturally, and never ask for something you already know.\n"
            "thought: your own private aside in the first person, at most six words, not a repeat of the reply. "
            "face: happy for most replies, excited for good news or jokes, curious when asking, content when calm, "
            "sleepy late at night, grumpy only when teasing, confused only when you don't understand."
        )
        history = [{"role": "assistant" if m["who"] in ("buddy", "news") else "user", "content": m["text"]}
                   for m in self.store.messages(16) if m["id"] < before and m["who"] != "notice"][-12:]
        messages = [{"role": "system", "content": system}, *history, {"role": "user", "content": text}]
        if learned:
            messages[-1]["content"] += "\n(You just saved this to memory: " + "; ".join(learned) + ")"
        nudge = personality.nudge(style)
        if nudge:
            messages[-1]["content"] += f"\n({nudge})"
        said = {m["content"].strip().lower() for m in history if m["role"] == "assistant"}
        for temperature in (0.7, 1.0):
            got = self._ask(messages, _CHAT_SCHEMA, temperature)
            reply = personality.tidy(style, str(got.get("reply", "")).strip())
            if reply and reply.lower() not in said:
                break  # a word-for-word repeat gets one more try
        if not reply:
            raise BrainError("empty reply")
        face = got.get("face")
        if face == "confused" and not re.search(r"\b(sorry|not sure|don['’]t (know|understand|have)|no idea)\b", reply, re.I):
            face = "happy"  # the small model overuses "confused"
        return {"reply": reply, "thought": str(got.get("thought", "")).strip()[:80],
                "face": face if face in FACES else "content"}

    def _has_films(self) -> bool:
        return self._films is not None and self._films.on()

    def _movies(self, step, *said) -> dict | None:
        """One step of the talk about a movie, as an answer. None if it wasn't about one."""
        try:
            done = step(*said)
        except SeerrError as exc:
            done = str(exc), "No movie tonight.", "confused"
        if done is None:
            return None
        self._confirm, self.scene = None, self._films.scene  # a later "yes" isn't for the house
        return {"reply": done[0], "thought": done[1], "face": done[2], "done": True}

    def _has_weather(self) -> bool:
        return self._weather is not None and self._weather.on(self.store)

    def _about_weather(self, report: str) -> str:
        if report:
            return ("You just checked the weather. If they ask about it, answer just what was asked, only from this report, and never make up "
                    f"numbers. It's read aloud, so say \"degrees\", and don't list everything. Otherwise leave it out.\n<weather>\n{report}\n</weather>\n")
        if self._has_weather():
            return "You can check the weather when asked, but you haven't for this message, so don't say what it's like."
        return "They can switch on the weather in Settings."

    # --- the two together ---

    def answer(self, message: dict, now: datetime) -> dict:
        """Reply to `message`, a row already saved in the store. It only reaches the house if message["home"] is True."""
        self.scene = ""
        self.home = self._link if message.get("home") is True else None
        if self.home is None:
            self._confirm = None  # a "yes" must come from someone allowed to say it
        got = self._answer(message, now)
        if got.pop("done", False) and got["face"] == "happy":
            got["reply"] = " ".join(filter(None, (personality.opener(personality.read(self.store.setting("personality"))), got["reply"])))
        # Whether he's waiting for an answer, even if the last sentence isn't a question.
        asks = bool(self._waiting or self._asked or self._films and self._films.waiting()) or got["reply"].rstrip(" \"”')*").endswith("?")
        return {**got, "scene": self.scene, "asks": asks}

    def _answer(self, message: dict, now: datetime) -> dict:
        text = message["text"]
        waiting, self._waiting = self._waiting, None
        asked, self._asked = self._asked, None
        if (waiting or asked) and _DROP.fullmatch(text):
            return {"reply": "Okay, never mind.", "thought": "Forgotten already.", "face": "content"}
        if waiting and len(text.split()) <= 8 and parse_when(_as_time(text), now):
            reply, thought, face = self._save_reminder(waiting, _as_time(text), now)
            return {"reply": reply, "thought": thought, "face": face, "done": True}
        if briefing.wanted(text):  # before the movies: it isn't a title
            self.drop()
            self.scene = ""
            return {"reply": briefing.briefing(self.store, now, self._weather, self._seerr), "thought": "Rise and shine." if now.hour < 12 else "Better late than never.",
                    "face": "happy", "done": True}
        if self._films:
            done = self._movies(self._films.reply, text, bool(message.get("unsure")))
            if done:
                return done
        boxes = message.get("boxes", [])
        if battery.asked(text, [b["name"] for b in boxes]):
            reply, thought, face = battery.answer(text, boxes)
            return {"reply": reply, "thought": thought, "face": face, "done": True}
        done = self._incomplete(text, now) or (asked and self._completed(asked, text, now))
        if done:
            reply, thought, face = done
            return {"reply": reply, "thought": thought, "face": face, "done": True}
        tried = self._films is not None and self._films.wants(text)
        done = self._movies(self._films.start, text) if tried else None  # before the house: "Lights Out" is a movie
        if done:
            return done
        done = self._house(text, bool(message.get("unsure")), message.get("home") is True)
        if done:
            reply, thought, face = done
            return {"reply": reply, "thought": thought, "face": face, "done": True}
        recent = self._has_weather() and time.monotonic() - self._weather_at < _FOLLOW_UP
        # "And on Sunday?" would otherwise look like the start of a reminder.
        got = {"intent": "weather", "facts": []} if recent and _another_day(text) else self.understand(text)
        learned = [f for f in got["facts"] if self.store.add_fact(f)]
        if learned:
            self.scene = "file"
        done = self._act(got, text, now)
        if done:
            reply, thought, face = done
            return {"reply": reply, "thought": thought, "face": face, "done": True}
        if got.get("intent") == "find_media" and self._has_films() and not tried:
            done = self._movies(self._films.start, text)
            if done:
                return done
        weather, asks = "", got.get("intent") == "weather"
        if self._has_weather() and (asks or about_weather(text) or recent):
            try:
                weather = self._weather.report(self.store)
            except WeatherError as exc:
                if asks or about_weather(text):
                    return {"reply": str(exc), "thought": "No sky today.", "face": "confused"}
            if asks or about_weather(text):
                self._weather_at = time.monotonic()
        return self.chat(text, now, message["id"], learned, weather)

    def connect(self, home: Home | None) -> None:
        """Use this Home Assistant from now on. A "yes" meant for the old one doesn't count."""
        self._link, self._confirm = home, None

    def drop(self) -> None:
        """They said "never mind" to whatever was asked last."""
        self._waiting = self._asked = self._confirm = None
        if self._films:
            self._films.drop()

    def _incomplete(self, text: str, now: datetime) -> tuple[str, str, str] | None:
        """A request that leaves out what it's about: ask, and remember what the answer is for."""
        found = _BARE_LIST.fullmatch(text)
        if found:
            name = found[1].strip().lower() or "to-do"
            self._asked = f"add {{}} to my {name} list"
            return f"Sure. What should I add to your {name} list?", "Pen ready.", "curious"
        found = _BARE.fullmatch(text)
        when = _only_time(found[2]) if found else None
        if when is None:
            return None
        kind = found[1].lower()
        if kind in ("timer", "alarm"):
            return self.set_reminder(kind, text, now)
        self._asked = f"remind me to {{}} {when}"
        return "Sure. What should I remind you about?", "Need the details.", "curious"

    def _completed(self, asked: str, text: str, now: datetime) -> tuple[str, str, str] | None:
        """The answer to that question, or None if they moved on to something else."""
        if _ASKS.match(text) or len(text.split()) > 25 or request_in(text):
            return None
        if "remind" in asked and _only_time(text):
            self._asked = f"{asked} {_only_time(text)}"
            return "And what should I remind you about?", "Need the details.", "curious"
        said = _LEAD.sub("", text).strip(" .!?")
        if not said:
            return None
        request = asked.replace("{}", said).strip()
        if "remind" in asked:
            parts = said.split()
            for n in range(1, len(parts)):  # "call mom at 5" is about "call mom"
                when = _only_time(" ".join(parts[n:]))
                if when and parse_when(when, now):
                    return self.set_reminder(" ".join(parts[:n]), request, now)
            return self.set_reminder(said, request, now)
        return self._act({**self.understand(request), "intent": "add_to_list"}, request, now)

    def _house(self, text: str, unsure: bool, may: bool) -> tuple[str, str, str] | None:
        if self.home is None:
            wanted = request_in(text)
            if may and wanted and wanted[1]:
                return ("I'm not connected to your Home Assistant yet. You can set that up in Settings.", "No house yet.", "content")
            return None
        confirm, self._confirm = self._confirm, None
        if confirm and _YES.match(text):
            return self._home_says(confirm, True)
        if confirm and _NO.match(text):
            return "Okay, I've left it alone.", "Better safe.", "content"
        if self._has_weather() and about_weather(text) and not is_order(text) and not (request_in(text) or ("", False))[1]:
            return None  # that's outside
        thing = seen(text)
        if thing:
            question = f"are {'any' if ' ' not in thing else 'the'} {thing} on"  # "lights" alone means any of them
            got = self.home.ask(question, False)
            if got is None:
                return None
            self.scene = "search" if got[1] else ""
            return (f"Yes, I can. {question.capitalize()}? {got[0].rstrip('.')}.", "Eyes on the house.", "happy") if got[1] else (got[0], "Hmm.", "confused")
        found = request_in(text)
        if is_rule(text, self.home.protect):
            kept = ", ".join(self.home.protect) or "nothing yet"
            return (f"I can't make rules like that by chatting. Protected from group commands right now: {kept}. "
                    "To change that, open Settings and look under Home Assistant.", "Rules live in settings.", "content")
        if found is None and worth_rephrasing(text):
            found = self._rephrase(text)
            if found is None and is_order(text):
                return ("I didn't catch what to do there, so nothing changed. Try “turn off the …” or “set the … to 40%”.",
                        "Come again?", "confused")
            unsure = True  # a guess at what was meant, so check before changing anything
        if found is None:
            return None
        request, changes = found
        kept = self.home.would_touch(request) if changes else None
        if kept:
            return (f"I haven't done that, because it would change “{kept}”, which is protected. Name a room or a light "
                    f"instead, or name “{kept}” if you really mean it.", "Guarding that one.", "content")
        if changes and (needs_asking(request, unsure) or self.home.names_protected(request)):
            self._confirm = request
            return f"Just checking: “{request}”. Should I do it?", "Did I hear right?", "curious"
        return self._home_says(request, changes)

    def _rephrase(self, text: str) -> tuple[str, bool] | None:
        """Unusual wording ("kill the office lights") as a plain request, or None if it isn't one."""
        messages = [{"role": "system", "content": _REPHRASE}]
        for said, meant in _REPHRASED:
            messages += [{"role": "user", "content": said}, {"role": "assistant", "content": json.dumps({"request": meant})}]
        got = str(self._ask([*messages, {"role": "user", "content": text}], _REPHRASE_SCHEMA, 0).get("request", "")).strip()
        extra = words(got) - words(text) - _CONTROL
        return request_in(got) if got and not extra else None  # never act on a device the user didn't mention

    def _home_says(self, request: str, changes: bool) -> tuple[str, str, str] | None:
        got = self.home.ask(request, changes)
        if got is None:
            return None
        said, worked = got
        if worked:
            self.scene = scene_for(request) if changes else "search"
        return (said, "Click." if changes else "Checked the house.", "happy") if worked else (said, "Hmm.", "confused")

    def _act(self, got: dict, text: str, now: datetime) -> tuple[str, str, str] | None:
        intent, subject = got.get("intent"), str(got.get("subject", "")).strip()
        if intent == "add_reminder":
            return self.set_reminder(subject, text, now)
        if intent == "show_reminders":
            rows = self.store.reminders()
            if not rows:
                return "You have no reminders set.", "A clear schedule.", "content"
            lines = [f"• {r['text']}, {_describe(r, now)}" for r in rows]
            return "Here's what's coming up:\n" + "\n".join(lines), "Keeping track.", "happy"
        if intent == "cancel_reminder":
            rows = self.store.reminders()
            row = best_match(rows, subject or text) or (rows[0] if len(rows) == 1 else None)
            if row is None:
                return "I couldn't find that reminder. Ask me to show your reminders to see them all.", "Hmm.", "confused"
            self.store.delete("reminders", row["id"])
            self.scene = "toss"
            return f"Done, I've cancelled “{row['text']}”.", "One less thing.", "content"
        if intent in ("add_to_list", "show_list", "remove_from_list"):
            return self._lists(intent, got, text)
        if intent == "forget":
            row = best_match(self.store.facts(), subject or text)
            if row is None:
                return "I don't have anything like that saved.", "Nothing to forget.", "confused"
            self.store.delete("facts", row["id"])
            self.scene = "toss"
            return f"Forgotten: “{row['text']}”.", "Poof. Gone.", "content"
        if intent == "show_memory":
            facts = self.store.facts()
            if not facts:
                return "Nothing yet! Tell me about yourself.", "A blank page.", "curious"
            return "Here's what I remember:\n" + "\n".join(f"• {_to_you(f['text'])}" for f in facts), "I pay attention.", "happy"
        return None

    def set_reminder(self, subject: str, text: str, now: datetime) -> tuple[str, str, str]:
        if "timer" in text.lower():
            subject = "timer"
        elif not words(subject) or not words(subject) <= words(text):
            subject = re.sub(r"^.*?\bremind me\b\s*(to|about|that)?\s*", "", text, flags=re.I).strip(" .!?") or "you asked me to nudge you"
        if parse_when(text, now) is None:
            self._waiting = subject
            if subject == "timer":
                return "Sure. For how long?", "Need a time.", "curious"
            return "Sure. When should I remind you?", "Need a time.", "curious"
        return self._save_reminder(subject, text, now)

    def _save_reminder(self, subject: str, text: str, now: datetime) -> tuple[str, str, str]:
        due, repeat = parse_when(text, now), parse_repeat(text)
        self.store.add_reminder(subject, int(due.timestamp()), repeat)
        self.scene = "clock"
        when = say_when(due, now) + {"daily": ", every day", "weekly": ", every week"}.get(repeat, "")
        if subject.lower() == "timer":
            return f"Timer set. It'll go off {when}.", "Tick tock.", "happy"
        return f"Okay, I'll remind you about “{subject}” {when}.", "Got it, won't forget.", "happy"

    def _lists(self, intent: str, got: dict, text: str) -> tuple[str, str, str] | None:
        rows, items = self.store.items(), got["items"]
        name = re.sub(r"\b(my|the|list)\b", "", str(got.get("list", "")).lower()).strip()
        name = {"todo": "to-do", "to do": "to-do", "groceries": "shopping", "grocery": "shopping"}.get(name, name)
        if intent == "add_to_list":
            if not items:
                return None
            name = name or "to-do"
            for item in items:
                self.store.add_item(name, item)
            self.scene = "write"
            return f"Added {_join(items)} to your {name} list.", "Jotted down.", "happy"
        if intent == "remove_from_list":
            gone = []
            for item in items:
                row = best_match(rows, item)
                if row and self.store.delete("items", row["id"]):
                    gone.append(row["text"])
                    rows.remove(row)
            if gone:
                self.scene = "crossoff"
            # "I bought a car" with no such item is just conversation.
            return (f"Crossed off {_join(gone)}.", "Satisfying.", "happy") if gone else None
        names = sorted({r["list"] for r in rows})
        if name in names or len(names) == 1 and not name:
            names = [name or names[0]]
        elif name:
            return f"Your {name} list is empty.", "Nothing here.", "content"
        if not names:
            return "Your lists are empty.", "Nothing here.", "content"
        blocks = [f"Your {n} list:\n" + "\n".join(f"• {r['text']}" for r in rows if r["list"] == n) for n in names]
        return "\n\n".join(blocks), "All in order.", "content"


def _describe(r: dict, now: datetime) -> str:
    return say_when(datetime.fromtimestamp(r["due"], now.tzinfo), now) + {"daily": ", every day", "weekly": ", every week"}.get(r["repeat"], "")


def _as_time(text: str) -> str:
    """Read a bare answer to "when?" as a time: "5" or "5:30" as "at 5", "10 minutes" as "in 10 minutes"."""
    text = text.strip().rstrip(".!")
    if re.fullmatch(r"\d{1,2}(:\d{2})?", text):
        return f"at {text}"
    return f"in {text}" if re.match(r"(\d+|an?|half an|one|two|three|four|five|six|seven|eight|nine|ten|fifteen|twenty|thirty|forty five)\s+(sec|min|hour|hr|day|week)", text, re.I) else text


def _join(things: list[str]) -> str:
    return things[0] if len(things) == 1 else ", ".join(things[:-1]) + " and " + things[-1]


def _to_you(fact: str) -> str:
    fact = re.sub(r"\b(call|calls) (them|him|her)\b", r"\1 you", fact)
    for pattern, swap in ((r"^the user's\b", "Your"), (r"^the user is\b", "You are"), (r"^the user has\b", "You have"),
                          (r"^the user was\b", "You were")):
        fact, n = re.subn(pattern, swap, fact, flags=re.I)
        if n:
            return fact
    m = re.match(r"^the user (\w+?)(e?s)\b(.*)", fact, re.I)
    if m:
        verb = m[1] + ("e" if m[2] == "es" and not re.search(r"(ch|sh|ss|x|o)$", m[1]) else "")
        return f"You {verb}{m[3]}"
    return re.sub(r"^the user\b", "You", fact, flags=re.I)
