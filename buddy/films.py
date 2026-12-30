"""The talk about a movie or show: which one, which seasons, and only then the request.

The model only reads what someone is looking for. What exists comes from Seerr, and nothing is requested before a yes or a clear pick.
"""

import json
import re
import time
from collections.abc import Callable

from buddy.home import request_in
from buddy.seerr import Seerr, _same_person, plain
from buddy.store import words

_PATIENCE = 600  # seconds in which a question of ours can still be answered
_WHAT = r"(?:movies?|films?|(?:tv |television )?shows?|(?:tv |mini)?series|seasons?|documentar(?:y|ies)|anime|cartoons?|sitcoms?|jellyfin|seerr)"
_WANTS = re.compile(r"\b(?:find|get|grab|request|download|add|look (?:for|up)|search(?: for)?|order|do (?:we|you|i) have|(?:is|have) .* (?=(?:in|on) jellyfin))\b.*\b" + _WHAT + r"\b", re.I | re.S)
_NOT = re.compile(r"\b(remind(?:ers?)?|timer|alarm|list)\b", re.I)
_FILLER = re.compile(r"\b(?:hey|hi|ok|okay|bob|please|can|could|would|will|you|u|i|we|me|us|need|want|like|to|for|a|an|another|some|any|the|new|good|with|help|something|watch|see|on|in|from|my|our|it|"
                     r"find|get|grab|request|download|add|look|up|search|order|do|have|tv|television|thanks|thank|this|that|tonight|now|" + _WHAT + r")\b|[^\w]+", re.I)
#: "find me the movie Lights Out": what follows is the title, whatever the model makes of it.
_TITLED = re.compile(r"\W*(?:(?:hey|hi|ok|okay|bob|please|can|could|would|will|you)\W+)*(?:find|get|grab|request|download|add|look (?:for|up)|search for|order)\b.*?\b(?:movie|film|show|series)\s+(?:called |named |titled )?"
                     r"(?!(?:where|with|about|that|which|from|to|for|on|in|is|and|started|going|please|tonight|today|now|this|something|thanks?)\b)([^.!?]{1,60}?)(?: (?:for (?:me|us)|please|(?:to|on|in) jellyfin))*\W*", re.I)
_YES = re.compile(r"\W*(yes|yeah|yep|yup|ya|sure|ok|okay|do it|go (?:ahead|for it)|please(?: do)?|correct|perfect|that['’]?s (?:it|right|the one)|that one|(?:request|get|download|add|grab) (?:it|that))\b(?!.*\b(no|not|don['’]t|but)\b)", re.I)
_NO = re.compile(r"\W*(?:no|nope|nah|not (?:that|it|those|these)|none|neither|wrong|that['’]?s not)\b", re.I)
_STOP = re.compile(r"\W*(?:(?:no|nah|nope|ok|okay)\W+)?(?:stop|cancel|never ?mind|forget (?:it|about it)|nothing|no thanks?|no thank you|don['’]?t)(?:\W+(?:it|that|thanks|thank you|bob|bother|request it|get it))*\W*", re.I)
_LOST = re.compile(r"\W*(?:no|nope|nah|(?:i )?(?:don['’]?t|do not) (?:know|remember)|(?:i['’]m )?not sure|no idea|no clue)\W*", re.I)
#: Not the name of a movie, when we just asked for one.
_ELSE = re.compile(r"\W*(?:(?:what|who|when|where|why|how|is|are|do|does|did|can|could)\b.*\?\W*$|(?:tell|show|give) me\b|(?:turn|set|play|add|put|remind)\b)", re.I)
_YEAR = re.compile(r"\b(19\d\d|20\d\d)\b")
_NUMBERS = {w: n for n, w in enumerate("one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen".split(), 1)}
_ORDINALS = {w: n for n, w in enumerate("first second third fourth fifth sixth seventh eighth ninth tenth".split(), 1)}

_SCHEMA = {"type": "object", "properties": {"about": {"type": "boolean"}, "kind": {"type": "string", "enum": ["movie", "tv", ""]}, "title": {"type": "string"},
                                            "year": {"type": "string"}, "actor": {"type": "string"}}, "required": ["about", "kind", "title", "year", "actor"]}
_READ = ("The user is looking for one movie or TV show to add to their library. Read their message and fill in the JSON.\n"
         "about: true if the message says which movie or show they want, or something about it. False if it's about anything else, or only asks for your opinion.\n"
         "kind: movie, tv, or empty if they don't say. title: its title, spelled right. If they describe it instead of naming it, the best-known real one that fits. "
         "Empty if they only give a year or a person. year and actor: only if they say so.")
_EXAMPLES = [
    ("can you find me the movie the martian", {"about": True, "kind": "movie", "title": "The Martian", "year": "", "actor": ""}),
    ("the one with Jeff Goldblum", {"about": True, "kind": "", "title": "", "year": "", "actor": "Jeff Goldblum"}),
    ("get season 2 of fargo", {"about": True, "kind": "tv", "title": "Fargo", "year": "", "actor": ""}),
    ("it's from 1986 I think", {"about": True, "kind": "", "title": "", "year": "1986", "actor": ""}),
    ("the movie where the ship hits an iceberg", {"about": True, "kind": "movie", "title": "Titanic", "year": "", "actor": ""}),
    ("do you have a favorite movie?", {"about": False, "kind": "", "title": "", "year": "", "actor": ""}),
    ("what time is it?", {"about": False, "kind": "", "title": "", "year": "", "actor": ""}),
]
Said = tuple[str, str, str]  # what to say, the thought, the face


def wants(text: str) -> bool:
    """Whether this asks for a movie or show, by its wording alone."""
    return bool(_WANTS.search(text)) and not _NOT.search(text)


class Films:
    def __init__(self, seerr: Seerr, ask: Callable[[list[dict], dict, float], dict], user: int) -> None:
        self._seerr, self._ask, self._user = seerr, ask, user
        self.scene = ""
        self._open: dict | None = None  # what we asked last, and what we know so far
        self._until = 0.0

    def on(self) -> bool:
        return self._seerr.on()

    def library(self) -> str:
        return self._seerr.library()

    def waiting(self) -> bool:
        return self._open is not None

    def drop(self) -> None:
        self._open = None

    def _wait(self, step: str, known: dict, options: list[dict] = (), **more) -> None:
        self._open = {"step": step, "known": known, "options": list(options), **more}
        self._until = time.monotonic() + _PATIENCE

    def wants(self, text: str) -> bool:
        return self.on() and wants(self._known(text))

    def _known(self, text: str) -> str:
        """Their own name for the library as "jellyfin", so it isn't taken for part of a title. "myFlix" is often heard as "my flicks"."""
        name = re.sub(r"[^a-z0-9]", "", self._seerr.library().lower())
        if len(name) < 3:
            return text
        spelled = r"[\s-]?".join(name.removesuffix("flix")) + (r"[\s-]?fli(?:x|cks|ks|cs)" if name.endswith("flix") else "")
        return re.sub(rf"\b{spelled}\b", "jellyfin", text, flags=re.I)

    # --- a new request ---

    def start(self, text: str) -> Said | None:
        """Someone wants a movie or show. None if it turns out they don't."""
        self.scene, self._open, text = "", None, self._known(text)
        said = set(re.findall(r"\w+", text.lower()))
        kind = "movie" if said & {"movie", "movies", "film", "films"} else "tv" if said & {"show", "shows", "series", "season", "seasons", "sitcom"} else ""
        known = {"kind": kind, "title": "", "year": 0, "actor": "", "seasons": text if "season" in text.lower() else "", "skip": set()}
        titled = _TITLED.fullmatch(text)
        title = titled[1].strip(" \"“”'") if titled else ""  # "It" and "Up" are movies too
        if not title and not _FILLER.sub("", text):
            self._wait("what", known)
            return f"Sure. What's the {'show' if kind == 'tv' else 'movie'} called? The year or who's in it helps too.", "Popcorn time.", "curious"
        return self._more(text, known, title)

    # --- an answer to what we asked ---

    def reply(self, text: str, unsure: bool = False) -> Said | None:
        """None if nothing was asked, or they moved on to something else."""
        self.scene = ""
        now, self._open, text = self._open, None, self._known(text)
        if now is None or not self.on() or time.monotonic() > self._until:
            return None
        step, known, options = now["step"], now["known"], now["options"]
        if _STOP.fullmatch(text) or step in ("what", "more") and _LOST.fullmatch(text):
            return "Okay, never mind.", "Maybe another night.", "content"
        if step == "seasons":
            picked = _seasons(text, options[0])
            if picked is None and _NO.match(text):
                return "Okay, I've left it alone.", "Maybe another night.", "content"
            if picked is None and len(text.split()) <= 6 and not request_in(text):
                self._wait("seasons", known, options)
                return "Which seasons? You can say all of them, the latest, or a number.", "Which ones?", "curious"
            return None if picked is None else self._request(options[0], picked)
        if step == "confirm" and _YES.match(text) and not _YEAR.search(text):
            return self._take(options[0], known)
        if step == "confirm" and not _NO.match(text) and _pick(text, options, named=True):
            return self._take(options[0], known)
        if step == "which":
            if re.fullmatch(r"\W*(?:both|all|every ?one)(?: (?:of them|three|two))?(?: please)?\W*", text, re.I):
                self._wait("which", known, options)
                return "One at a time, please. Which one first?", "Slow down.", "curious"
            item = _pick(text, options)
            if item and unsure:  # misheard, maybe
                self._wait("confirm", known, [item])
                return f"{_name(item, options)}. Should I request it?", "Did I hear right?", "curious"
            if item:
                return self._take(item, known)
        if step in ("confirm", "which") and _NO.match(text) or step == "which" and _LOST.fullmatch(text):
            known["skip"] |= {(o["kind"], o["id"]) for o in options}
            if step == "which" and _LOST.fullmatch(text) or not re.sub(r"\b(?:thanks?|you|sorry|it|that|this|one|ones|them|these|those|of|not|is|isn['’]?t|either|movie|show)\b|[^\w]+", "", _NO.sub("", text, count=1), flags=re.I):
                self._wait("more", known)
                return "Okay, not that. If you meant another one, tell me the year or someone who's in it.", "Keep looking.", "curious"
            text = _NO.sub("", text, count=1).strip(" ,.")
        if request_in(text) or _NOT.search(text) or wants(text):
            return None  # something else, or a whole new request
        short = step in ("what", "more") and len(text.split()) <= 6 and not _ELSE.match(text)
        return self._more(text, known, text.strip(" .!?\"“”'") if short else "")

    def _more(self, text: str, known: dict, titled: str = "") -> Said | None:
        """Add what this says to what we know, and look."""
        had = ", ".join(filter(None, (known["title"], known["year"] and str(known["year"]), known["actor"])))
        messages = [{"role": "system", "content": _READ + (f"\nSo far they said they want: {had}." if had else "")}]
        for said, meant in _EXAMPLES:
            messages += [{"role": "user", "content": said}, {"role": "assistant", "content": json.dumps(meant)}]
        got, year = self._ask([*messages, {"role": "user", "content": text}], _SCHEMA, 0), _YEAR.search(text)
        if got.get("about") is not True:
            if not titled and not (year and known["title"] and len(text.split()) <= 6):
                return None
            got = {}
        if titled and not got.get("title") and not got.get("actor") and not (year and known["title"]):
            got["title"] = titled
        said, title, actor = words(text), str(got.get("title") or "").strip()[:150], str(got.get("actor") or "").strip()[:80]
        if not words(title) <= said and any(plain(title) == plain(meant["title"]) for _, meant in _EXAMPLES):
            title = ""  # small models like to copy the examples
        if not set(plain(actor).split()) & set(plain(text).split()):
            actor = ""
        guess = bool(title) and not set(plain(title).split()) & set(plain(text).split())
        if title and plain(title) != plain(known["title"]):
            known = {**known, "title": title, "year": 0, "actor": ""}
        if year and year[1] not in title:
            known["year"] = int(year[1])
        known["actor"] = actor or known["actor"]
        known["kind"] = known["kind"] or (got["kind"] if got.get("kind") in ("movie", "tv") else "")
        if not known["title"] and not known["actor"]:
            self._wait("more" if known["year"] else "what", known)
            return "What's it called, or who's in it?", "Need a clue.", "curious"
        self.scene = "search"
        options = self._seerr.find(known["kind"], known["title"], known["year"], known["actor"], known["skip"])
        if not options:
            self._wait("more", known)
            what = f"“{known['title']}”" if known["title"] else f"anything with {known['actor']}"
            clues = " and ".join(filter(None, (known["year"] and f"from {known['year']}", known["title"] and known["actor"] and f"with {known['actor']}")))
            known["year"], known["actor"] = 0, known["actor"] if not known["title"] else ""  # one of those may have been wrong
            return f"I couldn't find {what}{' ' + clues if clues else ''}. What else do you know: another title, the year, or someone in it?", "Hmm.", "confused"
        if len(options) == 1:
            item = options[0]
            already = self._already(item)
            if already:
                return already
            self._wait("confirm", known, options)
            return f"{'I think you mean' if guess else 'I found'} {_name(item)}. {_ask_about(item, known)}", "Found something.", "curious"
        self._wait("which", known, options)
        return f"I found a few: {'; '.join(_name(o, options) for o in options)}. Which one?", "So many movies.", "curious"

    # --- the request itself ---

    def _take(self, item: dict, known: dict) -> Said:
        already = self._already(item)
        if already:
            return already
        if item["kind"] == "movie":
            return self._request(item, [])
        missing = item["missing"]
        picked = _seasons(known["seasons"], item) if known["seasons"] else None
        if picked is None and len(missing) == 1:
            picked = missing
        if picked is None:
            self._wait("seasons", known, [item])
            some = "" if len(missing) == len(item["seasons"]) else " that you don't have yet"
            return f"{item['title']} has {len(missing)} seasons{some}. Do you want all of them, the latest, or a certain one?", "Binge time.", "curious"
        return self._request(item, picked)

    def _already(self, item: dict) -> Said | None:
        said = _already(item, self._seerr.library())
        if said and item["kind"] == "movie" and item["state"] == "asked":
            self._seerr.await_it(item, [], self._user)
            return said[0].replace("It'll show up", "I'll tell you when it's").replace(" once it's downloaded.", "."), *said[1:]
        return said

    def _request(self, item: dict, seasons: list[int]) -> Said:
        if item["kind"] == "tv":
            left = [s for s in seasons if s in item["missing"]]
            if not left:
                have = "that season" if len(seasons) == 1 else "those seasons"
                self._wait("seasons", {"seasons": ""}, [item])
                return f"{item['title']} doesn't have {have}, or you already do. You could still get {_count(item['missing'])}. Which one?", "Hmm.", "curious"
            seasons = left
        waits = self._seerr.request(item, seasons, self._user)
        self.scene = "write"
        part = "" if item["kind"] == "movie" else ", " + ("every season" if len(seasons) > 1 and seasons == item["seasons"] else _count(seasons))
        return (f"Done, I requested {_name(item, short=True)}{part}. " + ("An admin has to approve it first. " if waits else "") + f"I'll tell you when it's in {self._seerr.library()}.",
                "Popcorn's on.", "happy")


def _name(item: dict, others: list[dict] = (), short: bool = False) -> str:
    """"Dune, the 2021 movie with Timothée Chalamet and Rebecca Ferguson"."""
    cast = "" if short or not item["cast"] else " with " + " and ".join(item["cast"][:1 if others else 2])
    return f"{item['title']}, the {str(item['year']) + ' ' if item['year'] else ''}{'show' if item['kind'] == 'tv' else 'movie'}{cast}"


def _count(seasons: list[int]) -> str:
    names = [str(s) for s in seasons]
    return f"season {names[0]}" if len(names) == 1 else "seasons " + ", ".join(names[:-1]) + " and " + names[-1]


def _already(item: dict, library: str) -> Said | None:
    if item["kind"] == "tv" and not item["seasons"] and not item["state"]:
        return f"{_name(item)} doesn't have any seasons out yet, so I can't request it.", "Too early.", "content"
    if item["state"] == "here":
        return f"Good news, you already have {_name(item)}. It's in {library}.", "Already here.", "happy"
    if item["state"] == "asked" or item["kind"] == "tv" and not item["missing"]:
        return f"{_name(item)} has already been requested. It'll show up in {library} once it's downloaded.", "On its way.", "content"
    if item["state"] == "blocked":
        return f"{_name(item)} is on Seerr's blocklist, so I can't request it.", "Off limits.", "content"
    return None


def _ask_about(item: dict, known: dict) -> str:
    return "Should I request it?" if item["kind"] == "movie" or known["seasons"] or len(item["missing"]) == 1 else "Is that the one?"


def _pick(text: str, options: list[dict], named: bool = False) -> dict | None:
    """Which of these they mean, or None if it isn't clear. `named`: only by its year, title or place in the row."""
    def only(rows: list[dict]) -> dict | None:
        return rows[0] if len(rows) == 1 else None

    low = " ".join(re.sub(r"[^\w' ]+", " ", text.lower()).split())
    year = _YEAR.search(text)
    if year:
        return only([o for o in options if o["year"] == int(year[1])])
    # Nothing else may be said: "Toy Story 3" isn't "Toy Story".
    titled = [o for o in options if re.fullmatch(rf"(?:(?:{_AROUND}) )*{re.escape(plain(o['title']))}(?: (?:{_AROUND}))*", plain(text))]
    if len(titled) == 1:
        return titled[0]
    bare = re.fullmatch(r"(?:(?:i want|get|the|number|option|um|uh) )*(\w+)(?: (?:one|please|option))*", low)
    n = bare and (int(bare[1]) if bare[1].isdigit() else _NUMBERS.get(bare[1]) or _ORDINALS.get(bare[1]))
    if n:
        return options[n - 1] if 0 < n <= len(options) else None
    if named:
        return None
    if re.search(r"\blast (?:one|option)\b", low):
        return options[-1]
    dated = [o for o in options if o["year"]]
    if re.search(r"\b(?:new|newer|newest|latest|recent|most recent)\b", low):
        return only([o for o in dated if o["year"] == max(d["year"] for d in dated)])
    if re.search(r"\b(?:old|older|oldest|original|earliest)\b", low):
        return only([o for o in dated if o["year"] == min(d["year"] for d in dated)])
    kind = "movie" if re.search(r"\b(?:movie|film)\b", low) else "tv" if re.search(r"\b(?:show|series)\b", low) else ""
    if kind and only([o for o in options if o["kind"] == kind]):
        return only([o for o in options if o["kind"] == kind])
    actor = re.search(r"\b(?:with|has|starring|stars)\s+([\w'’.-]+(?:\s+[\w'’.-]+){0,2})", text, re.I)
    said = actor[1].split() if actor else []
    for n in range(len(said), 0, -1):  # "Joan Cusack in" isn't anyone, "Joan Cusack" is
        found = [o for o in options if any(_same_person(" ".join(said[:n]), name) for name in o["cast"])]
        if found:
            return only(found)
    return None


_AROUND = "yes|yeah|i|want|get|me|the|one|movie|film|show|series|called|um|uh|please|thanks"


def _seasons(text: str, item: dict) -> list[int] | None:
    """The seasons this names, or None if it doesn't. May hold ones that don't exist."""
    low = re.sub(r"[^\w-]+", " ", text.lower())
    low = re.sub(r"\b(" + "|".join(_NUMBERS) + r")\b(?<!that one)(?<!this one)(?<!st one)(?<!nd one)(?<!rd one)", lambda m: str(_NUMBERS[m[1]]), low)
    every = item["missing"]
    first = re.search(r"\bfirst (\d{1,2})\b", low)
    if first:
        return list(range(1, int(first[1]) + 1))
    if re.search(r"\b(?:latest|newest|last|recent|new)\b", low):
        return item["seasons"][-1:]
    span = re.search(r"\b(\d{1,2})\s*(?:-|to|through|thru|until)\s*(\d{1,2})\b", low)
    if span and int(span[1]) <= int(span[2]):
        return list(range(int(span[1]), int(span[2]) + 1))
    after = re.search(r"\bseasons?\s+((?:\d{1,2}\b\s*(?:and\s+)?)+)", low)  # "season 2 of 24"
    numbers = [int(n) for n in re.findall(r"\b\d{1,2}\b", after[1] if after else "" if re.search(r"\bof\b", low) else low)]
    numbers += [n for word, n in _ORDINALS.items() if re.search(rf"\b{word}\b", low)]
    if numbers:
        return sorted(set(numbers))
    if re.search(r"\b(?:all|every|everything|whole|entire|complete|both)\b", low) or _YES.match(text):
        return every
    return None
