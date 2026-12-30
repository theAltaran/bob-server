"""Which AI boB thinks with: Ollama on your own network, or OpenAI. An admin sets them up and picks the default; each person may pick the other.

Both are asked the same thing: some messages in, and an object of a given shape out.
"""

import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request

from buddy.accounts import Refused
from buddy.home import tidy_address
from buddy.store import Store

log = logging.getLogger("buddy.mind")

_OPENAI = "https://api.openai.com/v1"
_ELSEWHERE = "An admin can change that in Settings, under AI."
#: OpenAI lists everything a key may use. These aren't for chatting, or can't promise the shape of their answer.
_NOT_CHAT = re.compile(r"audio|realtime|image|tts|transcri|search|embed|instruct|codex|moderation|deep-research|-pro\b|vision|gpt-3|gpt-4(-|$)|^o1-|\d{4}-\d\d-\d\d$")
_DAY = 24 * 3600
_TRY = {"type": "object", "properties": {"reply": {"type": "string"}}, "required": ["reply"]}


class BrainError(Exception):
    """The AI could not be reached or gave nothing usable. `tell` is what to say about it."""

    def __init__(self, why: str, tell: str = "I can't reach my brain right now. Try me again in a minute.") -> None:
        super().__init__(why)
        self.tell = tell


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None  # or the key could be sent somewhere else


_open = urllib.request.build_opener(_NoRedirects).open


def _fetch(url: str, body: dict | None, key: str, timeout: float) -> dict:
    headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {key}"} if key else {})}
    with _open(urllib.request.Request(url, None if body is None else json.dumps(body).encode(), headers), timeout=timeout) as response:
        return json.load(response)


class Ollama:
    label = "Ollama"

    def __init__(self, url: str, model: str) -> None:
        self.url, self.model = url.rstrip("/"), model

    def models(self) -> list[str]:
        try:
            return sorted(m["name"] for m in _fetch(self.url + "/api/tags", None, "", 10)["models"] if "embed" not in m["name"])
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise BrainError(f"{type(exc).__name__}: {exc}", "I can't find Ollama at that address.") from exc

    def ask(self, messages: list[dict], schema: dict, temperature: float, timeout: float) -> str:
        body = {"model": self.model, "messages": messages, "stream": False, "format": schema, "think": False,
                "keep_alive": "15m", "options": {"temperature": temperature, "num_predict": 400, "num_ctx": 8192}}
        try:
            return _fetch(self.url + "/api/chat", body, "", timeout)["message"]["content"]
        except urllib.error.HTTPError as exc:
            with exc:
                tell = f"Ollama doesn't have the model {self.model}." if exc.code == 404 else "Ollama had a problem. Try me again in a minute."
                raise BrainError(f"Ollama answered {exc.code}", tell) from exc
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise BrainError(f"{type(exc).__name__}: {exc}", "I can't reach my brain right now. Is Ollama running? Try me again in a minute.") from exc


class OpenAI:
    label = "OpenAI"
    _EFFORTS = ("none", "minimal", "low", None)  # how much to think first. The least a model allows, as someone is waiting

    def __init__(self, key: str, model: str) -> None:
        self._key, self.model = key, model
        self._effort, self._warm = 0, True  # what this model turned out to accept

    def models(self) -> list[str]:
        try:
            found = _fetch(_OPENAI + "/models", None, self._key, 15)["data"]
            found.sort(key=lambda m: -m.get("created", 0))
            return [m["id"] for m in found if re.match(r"gpt-|o\d|chatgpt-", m["id"]) and not _NOT_CHAT.search(m["id"])]
        except urllib.error.HTTPError as exc:
            raise self._problem(exc)[0] from exc
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise BrainError(f"{type(exc).__name__}", "I can't reach OpenAI right now. Try me again in a minute.") from exc

    def ask(self, messages: list[dict], schema: dict, temperature: float, timeout: float) -> str:
        shape = {"type": "json_schema", "json_schema": {"name": "answer", "strict": True, "schema": _strict(schema)}}
        while True:
            effort = self._EFFORTS[self._effort]
            body = {"model": self.model, "messages": messages, "response_format": shape, "max_completion_tokens": 2000, "store": False,
                    **({"reasoning_effort": effort} if effort else {}), **({"temperature": temperature} if self._warm else {})}
            try:
                choice = _fetch(_OPENAI + "/chat/completions", body, self._key, timeout)["choices"][0]["message"]
            except urllib.error.HTTPError as exc:
                problem, about = self._problem(exc)
                if exc.code == 400 and "reasoning_effort" in about and effort:
                    self._effort += 1  # next best, and remember it
                elif exc.code == 400 and "temperature" in about and self._warm:
                    self._warm = False
                else:
                    raise problem from exc
                continue
            except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
                raise BrainError(type(exc).__name__, "I can't reach OpenAI right now. Try me again in a minute.") from exc
            if not choice.get("content"):
                raise BrainError("OpenAI declined or gave nothing", "I'd rather not answer that one. Try saying it another way.")
            return choice["content"]

    def _problem(self, exc: urllib.error.HTTPError) -> tuple[BrainError, str]:
        """What went wrong, and which option of ours it was about."""
        with exc:
            try:
                error = json.loads(exc.read(20000))["error"]
                code, about = str(error.get("code") or error.get("type") or ""), f"{error.get('param')} {error.get('message')}"
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                code = about = ""
        if exc.code == 401:
            tell = "OpenAI doesn't accept my key. " + _ELSEWHERE
        elif code in ("insufficient_quota", "billing_hard_limit_reached"):
            tell = "The OpenAI account is out of credit. Add some at platform.openai.com, under Billing."
        elif exc.code == 429:
            tell = "OpenAI says I'm asking too much. Try me again in a minute."
        elif exc.code in (403, 404):
            tell = f"This OpenAI key can't use {self.model or 'that'}. " + _ELSEWHERE
        elif exc.code == 400:
            tell = f"OpenAI's {self.model} can't do what I need. Another model may. " + _ELSEWHERE
        else:
            tell = "OpenAI is having trouble. Try me again in a minute."
        # Not its message: that can hold part of the key.
        return BrainError(f"OpenAI answered {exc.code} {code}"[:120], tell), about


def _strict(schema: dict) -> dict:
    """OpenAI wants every object closed, and doesn't take limits on lists."""
    out = {k: v for k, v in schema.items() if k != "maxItems"}
    if "properties" in out:
        out["properties"] = {k: _strict(v) for k, v in out["properties"].items()}
        out["required"], out["additionalProperties"] = list(out["properties"]), False
    if "items" in out:
        out["items"] = _strict(out["items"])
    return out


class Mind:
    """The AI in use, kept in the memory file. The OpenAI key never goes to a browser or into the log."""

    def __init__(self, store: Store, url: str = "", model: str = "") -> None:
        """`url` and `model`: the Ollama from .env. Only used the first time, after that Settings decides."""
        self._lock = threading.RLock()
        self._store = store.view(0)  # nobody's: these are for everyone
        if not self._store.setting("ai"):
            self._save({"provider": "ollama", "ollama": {"url": url, "model": model}, "openai": {"model": ""}})
        self._use()

    def _read(self) -> dict:
        return json.loads(self._store.setting("ai"))

    def _save(self, ai: dict) -> None:
        self._store.set_setting("ai", json.dumps(ai))

    def _use(self) -> None:
        ai = self._read()
        key = self._store.setting("openai_key")
        ais = {"ollama": Ollama(**ai["ollama"]), "openai": OpenAI(key, ai["openai"]["model"])}
        ready = {"ollama": all(ai["ollama"].values()), "openai": bool(key and ai["openai"]["model"])}
        # The default, and the other one if it's set up: someone may have picked that.
        self._ais = {p: ais[p] for p in ais if ready[p] or p == ai["provider"]}
        self._ai = self._ais[ai["provider"]]
        log.info("thinking with %s, %s", self._ai.label, self._ai.model)

    def _for(self, store: Store | None) -> "Ollama | OpenAI":
        """The AI this person picked, or the default if they didn't or it's gone."""
        return self._ais.get(store.setting("ai_choice"), self._ai) if store else self._ai

    def ask(self, messages: list[dict], schema: dict, temperature: float, timeout: float = 90, who: Store | None = None) -> dict:
        return _object(self._for(who).ask(messages, schema, temperature, timeout))

    def choose(self, store: Store, provider: str) -> None:
        """One person's own pick between the ones an admin set up. "" follows the default, whatever that becomes."""
        if provider and provider not in self._ais:
            raise Refused(400, "That AI isn't set up here.")
        store.set_setting("ai_choice", provider)

    def choice(self, store: Store) -> dict:
        """What someone who isn't an admin may know: no models, addresses or keys."""
        picked = store.setting("ai_choice")
        return {"now": self._for(store).label, "picked": picked if picked in self._ais else "", "default": self._ai.label,
                "all": {p: self._ais[p].label for p in ("ollama", "openai") if p in self._ais}}

    def about(self) -> dict:
        """What an admin's Settings may show."""
        ai, lists = self._read(), self._lists()
        return {"name": self._ai.label, "model": self._ai.model, "provider": ai["provider"], "ollama": ai["ollama"],
                "openai": {**ai["openai"], "key": bool(self._store.setting("openai_key"))},
                "models": {p: {"at": lists[p]["at"], "names": lists[p]["names"]} for p in lists if lists[p]["from"] == self._source(p, ai)}}

    def _lists(self) -> dict:
        """The models each AI had when we last looked."""
        return json.loads(self._store.setting("ai_models") or "{}")

    def _source(self, provider: str, ai: dict) -> str | None:
        """Where a list has to be from to be the right one."""
        return ai["ollama"]["url"] if provider == "ollama" else "openai" if self._store.setting("openai_key") else None

    def _wanted(self, provider: str, url: str, model: str) -> "Ollama | OpenAI":
        if provider == "ollama":
            address = tidy_address(url, 11434)
            if address is None:
                raise Refused(400, "That doesn't look like an address. Try something like http://192.168.1.20:11434")
            return Ollama(address, model)
        if provider != "openai":
            raise Refused(400, "I don't know that AI.")
        key = self._store.setting("openai_key")
        if not key:
            raise Refused(400, "Save an OpenAI API key first.")
        return OpenAI(key, model)

    def _list(self, ai: "Ollama | OpenAI") -> list[str]:
        """Ask for the models and remember them."""
        found = ai.models()
        provider, source = ("ollama", ai.url) if isinstance(ai, Ollama) else ("openai", "openai")
        with self._lock:
            lists = self._lists()
            before = lists.get(provider)
            lists[provider] = {"from": source, "at": time.time(), "names": found}
            self._store.set_setting("ai_models", json.dumps(lists))
        new = [n for n in found if before and before["from"] == source and n not in before["names"]]
        if new:
            log.info("%s has new models: %s", ai.label, ", ".join(new))
        return found

    # These wait for the AI, so run them beside the event loop.

    def look(self) -> None:
        """Once a day, see which models there are now. Never changes the one in use. Call it more often: it tries again if one was away."""
        ai, lists = self._read(), self._lists()
        for provider in ("ollama", "openai"):
            source, last = self._source(provider, ai), lists.get(provider)
            if not source or last and last["from"] == source and time.time() - last["at"] < _DAY:
                continue
            try:
                self._list(self._wanted(provider, ai["ollama"]["url"], ""))
            except (BrainError, Refused) as exc:
                log.warning("could not look for new models on %s: %s", provider, exc)

    def models(self, provider: str, url: str) -> list[str]:
        try:
            found = self._list(self._wanted(provider, url, ""))
        except BrainError as exc:
            raise Refused(400, exc.tell) from exc
        if not found:
            raise Refused(400, "There are no models there that I can use.")
        return found

    @staticmethod
    def _try(ai: "Ollama | OpenAI") -> None:
        try:
            _object(ai.ask([{"role": "user", "content": "Say hi, in one word."}], _TRY, 0, 50))
        except BrainError as exc:
            log.warning("could not use %s, %s: %s", ai.label, ai.model, exc)
            raise Refused(400, f"{exc.tell.replace(' ' + _ELSEWHERE, '')} Nothing was changed.") from exc

    def save(self, provider: str, url: str, model: str, active: bool) -> None:
        """Remember this model once it has shown that it works. If `active`, it's the default from the next message on."""
        if not re.fullmatch(r"[\w.:/@-]{1,200}", model, re.ASCII):
            raise Refused(400, "Pick a model first.")
        wanted = self._wanted(provider, url, model)
        self._try(wanted)
        with self._lock:
            ai = self._read()
            ai[provider] = {"url": wanted.url, "model": model} if provider == "ollama" else {"model": model}
            if active:
                ai["provider"] = provider
            self._save(ai)
            self._use()

    def save_key(self, key: str) -> None:
        """Keep an OpenAI key that works. Doesn't switch to OpenAI."""
        key = key.strip()
        if not re.fullmatch(r"[\x21-\x7e]{8,500}", key):
            raise Refused(400, "That doesn't look like a key. Copy the whole thing, with no spaces.")
        now = self._read()
        try:
            self._list(OpenAI(key, ""))
        except BrainError as exc:
            log.warning("could not use the new OpenAI key: %s", exc)
            raise Refused(400, f"{exc.tell.replace('my key', 'that key').replace(' ' + _ELSEWHERE, '')} Nothing was changed.") from exc
        if now["provider"] == "openai":
            self._try(OpenAI(key, now["openai"]["model"]))  # everyone is about to depend on it
        with self._lock:
            self._store.set_setting("openai_key", key)
            self._use()

    def forget_key(self) -> None:
        """Without a key it's back to Ollama."""
        with self._lock:
            self._store.set_setting("openai_key", "")
            ai = self._read()
            ai["provider"], ai["openai"] = "ollama", {"model": ""}
            self._save(ai)
            self._use()


def _object(text: str) -> dict:
    try:
        data = json.loads(text)
    except (ValueError, TypeError) as exc:
        raise BrainError("the answer wasn't JSON", "I lost my train of thought. Try me again.") from exc
    if not isinstance(data, dict):
        raise BrainError("model returned something other than an object")
    return data
