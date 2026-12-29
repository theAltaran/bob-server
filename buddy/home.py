"""The house: passes requests to Home Assistant's own Assist, which matches devices by fixed rules, not AI.

Only things exposed under Settings > Voice assistants > Expose can be reached. boB uses the token for nothing else.
"""

import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request

log = logging.getLogger("buddy.home")

_POLITE = re.compile(r"^\W*(?:(?:hey|hi|ok|okay)\s+)?(?:bob\b\W*)?(?:(?:please|(?:can|could|would|will) you(?: please)?|i (?:want|need) you to|i['’]d like you to)\s+)?"
                     r"(?:(?:please\s+)?(?:tell me|let me know|show me|check|see|find out|do you know)\s+(?=(?:if|whether|which|what|how|is|are)\b))?", re.I)
_WHETHER = re.compile(r"^(?:if|whether) (.+) (is|are) (on|off|open|closed|locked|unlocked)$", re.I)
_SEE = re.compile(r"^\W*(?:(?:hey|hi|ok|okay)\s+)?(?:bob\b\W*)?(?:can|do|are) you (?:able to )?(?:see|control|access|reach|find|have access to) (?:my |the )?(.*\b(?:lights?|lamps?|fans?|plugs?|switch(?:es)?))\W*$", re.I)
#: Worth a second look by the model, when the fixed patterns above don't match.
_DEVICE = re.compile(r"\b(lights?|lamps?|fans?|plugs?|outlets?|thermostat|heater|blinds?|curtains?|garage|doors?|windows?|locks?|temperature|humidity)\b", re.I)
_BROAD = re.compile(r"\b(all|every|everything|whole|entire|house)\b", re.I)
_LIGHTISH = re.compile(r"\b(lights?|lamps?|everything|house|plugs?|switch(es)?|devices?)\b", re.I)
_OTHER = re.compile(r"\b(remind|reminders?|timer|alarm clock|wake me|list)\b|\bset (an|the|my) alarm\b", re.I)
_ACTION = re.compile(
    r"(turn|switch|shut)\b.*\b(on|off)\b"
    r"|(dim|brighten|lock|unlock)\s+\w"
    r"|(open|close)\s+(the|my|all)\s+\w"
    r"|(set|change|turn (up|down))\b.*(\d|\b(brightness|temperature|thermostat|heat|colou?r|volume|lights?|lamp)\b)", re.I)
_QUESTION = re.compile(
    r"(is|are)\b.*\b(on|off|open|closed|locked|unlocked)(\s+(in|at|upstairs|downstairs|outside)\b.*)?$"
    r"|(which|what|how many)\b.*\b(lights?|doors?|windows?|switch(es)?|plugs?|locks?)\b.*\b(on|off|open|closed|locked|unlocked)(\s+in\b.*)?$"
    r"|(what['’]?s|what is)\s+the\b.*\b(temperature|humidity|thermostat)\b"
    r"|how (warm|hot|cold|humid)\s+is\b", re.I)
#: Too much, or too important, to do on one possibly misheard sentence.
_BIG = re.compile(r"\b(all|every|everything|whole|entire|house|doors?|locks?|unlock|garage|gate|alarm|oven|stove|heater)\b", re.I)


def request_in(text: str) -> tuple[str, bool] | None:
    """(the bare request, whether it changes something) if `text` is about the house, else None."""
    bare = _POLITE.sub("", text.strip(), count=1).rstrip(" .!?")
    bare = re.sub(r"\s*,?\s*please$", "", bare, flags=re.I)
    if _OTHER.search(bare):
        return None
    bare = _WHETHER.sub(lambda m: f"{m[2]} {m[1]} {m[3]}", bare)
    bare = re.sub(r"^(is|are) there (any|some)\b", r"are any", bare, flags=re.I)
    if _ACTION.match(bare):
        return bare, True
    return (bare, False) if _QUESTION.match(bare) else None


def seen(text: str) -> str | None:
    """"office lights" for "can you see the office lights?", else None."""
    m = _SEE.match(text.strip())
    return m[1] if m else None


_RULE = re.compile(r"\b(never|don['’]?t ever|don['’]?t|do not|always)\b.*\b(turn|switch|shut|touch|change|dim|open|close|lock|unlock)\b", re.I)
_ORDER = re.compile(r"(make|kill|put|get|turn|switch|shut|set|dim|start|stop|raise|lower|open|close|cut)\b", re.I)


def is_rule(text: str, protect: tuple[str, ...] = ()) -> bool:
    """"Never turn off tank1": a standing rule, not something to do now."""
    known = _DEVICE.search(text) or any(_plain(p) in _plain(text) for p in protect)
    return bool(_RULE.search(text) and known and not _OTHER.search(text))


def is_order(text: str) -> bool:
    return _ORDER.match(_POLITE.sub("", text.strip(), count=1)) is not None


def worth_rephrasing(text: str) -> bool:
    return bool(_DEVICE.search(text)) and not _OTHER.search(text) and len(text) <= 200


def _plain(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def scene_for(request: str) -> str:
    """Which stick figure scene shows this change."""
    way = re.search(r"\b(on|off)\b", request, re.I)
    if way and re.search(r"\b(lights?|lamps?)\b", request, re.I):
        return "light" + way[1].lower()
    return "lever"


def needs_asking(request: str, unsure: bool) -> bool:
    return unsure or _BIG.search(request) is not None


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None  # following one could hand the token to another server


_opener = urllib.request.build_opener(_NoRedirects)
_MAX_ANSWER = 2_000_000


def tidy_address(text: str, usual: int = 8123) -> str | None:
    """"192.168.1.5" or a link copied from the browser as "http://192.168.1.5:8123", or None if it isn't an address."""
    text = text.strip()
    guessed = "://" not in text
    try:
        parts = urllib.parse.urlsplit("http://" + text if guessed else text)
        host, port = parts.hostname or "", parts.port
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or "@" in parts.netloc or not re.fullmatch(r"[a-z0-9._-]+|[0-9a-f:.]+", host):
        return None
    scheme = parts.scheme
    if guessed and port is None:
        if re.search(r"\.[a-z][a-z0-9-]*$", host) and not host.endswith((".local", ".lan", ".home.arpa")):
            scheme = "https"
        else:
            port = usual
    return f"{scheme}://" + (f"[{host}]" if ":" in host else host) + (f":{port}" if port else "")


def connected(store) -> "Home | None":
    """The Home Assistant this person has set up."""
    got = store.home()
    return Home(got["url"], got["token"], protect=protected(got["protect"])) if got else None


def protected(text: str) -> tuple[str, ...]:
    return tuple(p.strip() for p in text.split(",") if p.strip())


class Home:
    def __init__(self, url: str, token: str, timeout: float = 12, protect: tuple[str, ...] = ()) -> None:
        self.protect = protect  # devices only touched when named
        self._url, self._token, self._timeout = url.rstrip("/"), token, timeout

    def _call(self, path: str, data: dict | None = None):
        request = urllib.request.Request(self._url + path, None if data is None else json.dumps(data).encode(),
                                         {"Authorization": "Bearer " + self._token, "Content-Type": "application/json"})
        with _opener.open(request, timeout=self._timeout) as response:
            return json.loads(response.read(_MAX_ANSWER))

    def problem(self) -> str:
        """What's wrong with the connection, or "" if it works."""
        try:
            if "message" in self._call("/api/"):
                return ""
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                return "Home Assistant didn't accept that token."
            if exc.code in (301, 302, 303, 307, 308):
                return "That address sends visitors on to another one. Use the address your browser ends up at."
        except (OSError, ValueError, TypeError) as exc:
            log.info("home check: %s", type(exc).__name__)
            return "I couldn't reach Home Assistant at that address."
        return "Something answered at that address, but it isn't Home Assistant."

    def names_protected(self, request: str) -> bool:
        return any(_plain(p) in _plain(request) for p in self.protect)

    def would_touch(self, request: str) -> str | None:
        """The protected device that `request` would change without naming it, or None if it's safe."""
        for name in self.protect:
            if _plain(name) in _plain(request):
                continue
            if _BROAD.search(request) and _LIGHTISH.search(request):
                return name
            # Home Assistant lists the devices a phrase covers when asked about their state.
            what = re.sub(r"^(turn|switch|shut|set|change|dim|brighten)\s+(up |down |on |off )?|\s+(on|off)$|\s+to\b.*$", "", request, flags=re.I)
            try:
                got = self._call("/api/conversation/process", {"text": f"are {what} on", "language": "en",
                                                               "agent_id": "conversation.home_assistant"})["response"]
                covered = [str(d.get("name", "")) for d in got.get("data", {}).get("success", [])]
            except (OSError, ValueError, KeyError, AttributeError):
                return name  # can't tell, so assume it would
            if any(_plain(c) == _plain(name) for c in covered):
                return name
        return None

    def ask(self, request: str, changes: bool) -> tuple[str, bool] | None:
        """(what to say, whether it worked), or None for a question Home Assistant doesn't recognise."""
        try:
            got = self._call("/api/conversation/process",
                             {"text": request, "language": "en", "agent_id": "conversation.home_assistant"})["response"]
            kind, said = got["response_type"], str(got["speech"].get("plain", {}).get("speech", "")).strip()
            code = got.get("data", {}).get("code")
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                return "Home Assistant didn't accept my key. Put a new one in Settings, under Home Assistant.", False
            return f"Home Assistant had a problem (error {exc.code}).", False
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            log.warning("home: %s", type(exc).__name__)
            unsure = " Check whether it happened before trying again." if changes else ""
            return "I didn't get an answer from Home Assistant." + unsure, False
        if kind != "error":
            return said or "Done.", True
        if code == "no_intent_match":
            return ("Home Assistant didn't understand that, so nothing changed. Try the device's exact name.", False) if changes else None
        return said or "Home Assistant couldn't do that.", False
