import io
import json
import urllib.error

import pytest
from test_accounts import add, body
from test_app import request, site  # noqa: F401

from buddy import mind as module
from buddy.brain import _CHAT_SCHEMA, _UNDERSTAND_SCHEMA
from buddy.mind import BrainError, Mind
from buddy.store import Store

KEY = "sk-test-0123456789"


class Net:
    """Ollama and OpenAI, pretending. `no`: options the model refuses, `fail`: how everything ends."""

    def __init__(self):
        self.asked, self.no, self.fail, self.answer = [], {}, None, '{"reply": "hi"}'

    def __call__(self, url, data, key, timeout):
        self.asked.append((url, data, key))
        if url.startswith("https://api.openai.com") and key != KEY:
            raise self.error(url, 401, "invalid_api_key", f"Incorrect API key provided: {key}")
        if self.fail:
            raise self.fail if not isinstance(self.fail, tuple) else self.error(url, *self.fail)
        if url.endswith("/api/tags"):
            return {"models": [{"name": "small:3b"}, {"name": "nomic-embed-text"}, {"name": "big:8b"}]}
        if url.endswith("/models"):
            return {"data": [{"id": i, "created": n} for n, i in enumerate(["gpt-4", "gpt-4o-mini", "tts-1", "gpt-6-luna", "gpt-6-luna-2026-09-01", "gpt-audio-mini", "text-embedding-3", "o3"])]}
        for option, values in self.no.items():
            if data.get(option) in values:
                raise self.error(url, 400, "unsupported_value", "no", option)
        return {"message": {"content": self.answer}, "choices": [{"message": {"content": self.answer}}]}

    @staticmethod
    def error(url, status, code, message="no", param=None):
        return urllib.error.HTTPError(url, status, "x", {}, io.BytesIO(json.dumps({"error": {"code": code, "message": message, "param": param}}).encode()))


@pytest.fixture
def net(monkeypatch):
    net = Net()
    monkeypatch.setattr(module, "_fetch", net)
    return net


def test_env_is_only_read_the_first_time(tmp_path, net):
    store = Store(tmp_path / "b.db")
    assert Mind(store, "http://a:1", "one").about()["ollama"] == {"url": "http://a:1", "model": "one"}
    mind = Mind(store, "http://b:2", "two")
    assert mind.ask([], {}, 0) == {"reply": "hi"} and net.asked[-1][0] == "http://a:1/api/chat" and net.asked[-1][1]["model"] == "one"


async def test_switching_and_back(site, net, caplog):
    buddy, port = site
    mind = buddy.hub.mind
    ai = lambda path, **data: request(port, "POST", path, data)
    pick = lambda provider, model, active=True: ai("/ai", provider=provider, url="http://ollama:11434", model=model, active=active)
    account = lambda: request(port, "GET", "/account")
    assert body((await ai("/ai/models", provider="ollama", url="ollama"))[1])["models"] == ["big:8b", "small:3b"]
    assert net.asked[-1][0] == "http://ollama:11434/api/tags"
    status, raw = await pick("openai", "o3")
    assert status == 400 and "key first" in raw
    status, raw = await ai("/ai/key", key="sk-wrong-key")
    assert status == 400 and "doesn't accept that key" in raw and "Nothing was changed" in raw and not mind.about()["openai"]["key"]
    assert (await ai("/ai/key", key=KEY))[0] == 200
    raw = (await account())[1]
    now = body(raw)["ai"]
    assert KEY not in raw and now["provider"] == "ollama" and now["openai"] == {"model": "", "key": True}  # saved, not switched
    assert now["models"]["openai"]["names"] == ["o3", "gpt-6-luna", "gpt-4o-mini"]
    assert (await pick("openai", ""))[0] == 400
    assert (await pick("openai", "o3", False))[0] == 200
    assert mind.about()["provider"] == "ollama" and mind.about()["openai"]["model"] == "o3"
    assert (await pick("openai", "gpt-6-luna"))[0] == 200
    assert net.asked[-1][2] == KEY and mind.about()["name"] == "OpenAI" and mind.about()["model"] == "gpt-6-luna"
    assert (await ai("/ai/key", key="sk-wrong-key"))[0] == 400
    assert mind.ask([], {}, 0) and net.asked[-1][2] == KEY  # still the one that works
    net.fail = (500, "x")
    assert (await pick("ollama", "big:8b"))[0] == 400 and mind.about()["provider"] == "openai"
    net.fail = None
    assert (await pick("ollama", "big:8b"))[0] == 200
    assert not net.asked[-1][2]  # OpenAI's key isn't for Ollama
    assert mind.about()["openai"] == {"model": "gpt-6-luna", "key": True}  # still there to go back to
    assert (await pick("openai", "o3"))[0] == 200
    assert (await ai("/ai/key/delete"))[0] == 200
    now = mind.about()
    assert now["provider"] == "ollama" and now["openai"] == {"model": "", "key": False} and "openai" not in now["models"]
    assert KEY not in caplog.text and "sk-wrong" not in caplog.text


def test_looks_for_new_models_once_a_day(tmp_path, net, monkeypatch):
    now = [1000000.0]
    monkeypatch.setattr(module.time, "time", lambda: now[0])
    mind = Mind(Store(tmp_path / "b.db"), "http://a:1", "one")
    net.fail = TimeoutError()
    mind.look()  # Ollama is off: no harm, and try again next time
    net.fail = None
    mind.look()
    assert [a[0] for a in net.asked] == ["http://a:1/api/tags"] * 2  # no OpenAI without a key
    mind.save_key(KEY)
    net.asked.clear()
    now[0] += 23 * 3600
    mind.look()
    assert net.asked == []
    now[0] += 2 * 3600
    mind.look()
    assert [a[0] for a in net.asked] == ["http://a:1/api/tags", "https://api.openai.com/v1/models"]
    got = mind.about()
    assert got["model"] == "one" and got["models"]["ollama"] == {"at": now[0], "names": ["big:8b", "small:3b"]}


async def test_only_admins(site, net):
    buddy, port = site
    _, sam = await add(port, "Sam")
    for path in ("/ai", "/ai/models", "/ai/key", "/ai/key/delete"):
        assert (await request(port, "POST", path, {"provider": "openai", "url": "", "key": KEY, "model": "o3"}, headers=sam))[0] == 403
    assert body((await request(port, "GET", "/account", headers=sam))[1])["ai"] == {"now": "Ollama", "picked": "", "default": "Ollama", "all": {"ollama": "Ollama"}, "owner": "Al"}
    assert net.asked == []


def test_it_finds_out_what_a_model_accepts(net):
    ai = module.OpenAI(KEY, "m")
    net.no = {"reasoning_effort": ("none", "minimal"), "temperature": (0.7,)}
    assert ai.ask([], _CHAT_SCHEMA, 0.7, 9) == net.answer
    first = len(net.asked)
    ai.ask([], _CHAT_SCHEMA, 0.7, 9)
    assert len(net.asked) == first + 1  # remembered
    sent = net.asked[-1][1]
    assert sent["reasoning_effort"] == "low" and "temperature" not in sent and sent["store"] is False
    net.no = {"reasoning_effort": ("none", "minimal", "low")}
    ai.ask([], _CHAT_SCHEMA, 0.7, 9)
    assert "reasoning_effort" not in net.asked[-1][1]


def test_the_shape_openai_wants():
    got = module._strict(_UNDERSTAND_SCHEMA)
    assert got["additionalProperties"] is False and set(got["required"]) == set(got["properties"])
    assert "maxItems" not in json.dumps(got) and "maxItems" in json.dumps(_UNDERSTAND_SCHEMA)


@pytest.mark.parametrize("fail, tell", [((429, "insufficient_quota"), "out of credit"), ((429, "rate_limit_exceeded"), "asking too much"), ((404, "model_not_found"), "can't use m"),
                                        ((500, "x"), "having trouble"), ((400, "x"), "Another model"), (TimeoutError(), "can't reach OpenAI")])
def test_what_he_says_when_it_fails(net, fail, tell):
    net.fail = fail
    with pytest.raises(BrainError) as caught:
        module.OpenAI(KEY, "m").ask([], _CHAT_SCHEMA, 0, 9)
    assert tell in caught.value.tell


@pytest.mark.parametrize("answer", ["not json", "[1]", ""])
def test_nonsense_answers(tmp_path, net, answer):
    net.answer = answer
    with pytest.raises(BrainError):
        Mind(Store(tmp_path / "b.db"), "http://a:1", "one").ask([], {}, 0)


async def test_people_pick_their_own(site, net):
    buddy, port = site
    mind = buddy.hub.mind
    sam_id, sam = await add(port, "Sam")
    view = buddy.store.view(sam_id)
    pick = lambda provider, headers=sam: request(port, "POST", "/account/ai", {"provider": provider}, headers=headers)
    ai = lambda path, **data: request(port, "POST", path, data)
    model = lambda who: (mind.ask([], {}, 0, who=who), net.asked[-1][1]["model"])[1]
    assert (await pick("openai"))[0] == 400  # not set up
    await ai("/ai/key", key=KEY)
    assert (await pick("openai"))[0] == 400  # no model yet
    await ai("/ai", provider="openai", url="", model="o3", active=False)
    assert model(view) == "small:3b"
    assert (await pick("openai"))[0] == 200 and (await pick("elsewhere"))[0] == 400
    assert model(view) == "o3" and model(buddy.store) == "small:3b"  # only theirs
    raw = (await request(port, "GET", "/account", headers=sam))[1]
    assert body(raw)["ai"] == {"now": "OpenAI", "picked": "openai", "default": "Ollama", "all": {"ollama": "Ollama", "openai": "OpenAI"}, "owner": "Al"}
    assert "o3" not in raw and "small:3b" not in raw and "11434" not in raw and KEY not in raw
    await pick("ollama")
    await ai("/ai", provider="openai", url="", model="o3", active=True)
    assert model(view) == "small:3b"  # kept what they picked
    await pick("")
    assert model(view) == "o3"  # follows the default
    _, kim = await add(port, "Kim")
    assert body((await request(port, "GET", "/account", headers=kim))[1])["ai"]["now"] == "OpenAI"  # new people too
    await pick("openai")
    await ai("/ai/key/delete")
    assert model(view) == "small:3b"  # it's gone, so the default
    assert (await pick("ollama", None))[0] == 400  # an admin's is the default itself
    await pick("ollama")
    await ai("/people/change", id=sam_id, admin=True)
    assert view.setting("ai_choice") == ""
