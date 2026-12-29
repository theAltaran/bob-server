"""What each person chooses in Settings: voice, personality and time zone."""

import json
from datetime import datetime
from zoneinfo import ZoneInfo

from buddy import personality
from buddy.brain import Brain
from buddy.store import Store
from test_accounts import add, body, make_key
from test_app import request, site  # noqa: F401


async def account(port, headers=None):
    return body((await request(port, "GET", "/account", headers=headers))[1])


async def test_each_person_has_their_own_voice(site):
    buddy, port = site
    sam, theirs = await add(port, "Sam", ["devices"])
    message = buddy.store.add_message("buddy", "Hello there everyone.")["id"]
    got = (await account(port))["voice"]
    assert (got["now"], got["speed"], got["all"]) == ("one", "1", {"one": "One", "two": "Two"})
    assert (await request(port, "POST", "/account/voice", {"voice": "two", "speed": "1.3"}))[0] == 200
    await request(port, "GET", f"/voice/{message}/0")
    assert buddy.hub.voice.last == ("two", "1.3")
    await request(port, "GET", f"/voice/{message}/0", headers=await make_key(port))
    assert buddy.hub.voice.last == ("two", "1.3")  # devices sound the same
    assert (await account(port, theirs))["voice"]["now"] == "one"
    for bad in ({"voice": "../x", "speed": "1"}, {"voice": "two", "speed": "99"}, {"voice": "two"}):
        assert (await request(port, "POST", "/account/voice", bad))[0] == 400
    assert (await request(port, "GET", "/voices/two/1.15"))[0] == 200 and buddy.hub.voice.last == ("two", "1.15")
    for path in ("/voices/three/1", "/voices/two/7"):
        assert (await request(port, "GET", path))[0] == 404
    assert (await request(port, "GET", "/voices/two/1", headers={}))[0] == 401
    buddy.hub.voice = None
    assert (await account(port))["voice"] is None


async def test_time_zones(site):
    buddy, port = site
    sam, theirs = await add(port, "Sam")
    zone = lambda name, unset=False, headers=None: request(port, "POST", "/account/timezone", {"zone": name, "only_if_unset": unset}, headers=headers)
    assert (await account(port))["timezone"] == "America/New_York"
    assert (await zone("Asia/Tokyo", True))[0] == 200
    assert (await zone("Europe/Paris", True))[0] == 200  # a second browser doesn't change it
    assert (await account(port))["timezone"] == "Asia/Tokyo" and buddy.now().tzinfo.key == "Asia/Tokyo"
    assert (await zone("Europe/London"))[0] == 200
    assert (await account(port))["timezone"] == "Europe/London" and (await account(port, theirs))["timezone"] == "America/New_York"
    for bad in ("Mars/Base", "../../etc/passwd", ""):
        assert (await zone(bad))[0] == 400


def test_reminders_use_the_persons_own_time(tmp_path):
    store = Store(tmp_path / "b.db")
    brain = Brain(store, url="http://x", model="m", name="Bud")
    brain._ask = lambda *a: {"intent": "add_reminder", "subject": "tea", "items": [], "list": "", "facts": []}
    for zone in ("Asia/Tokyo", "America/Los_Angeles"):
        tz = ZoneInfo(zone)
        reply = brain.answer(store.add_message("me", "remind me about tea at 5pm"), datetime(2026, 12, 28, 14, tzinfo=tz))["reply"]
        assert "at 5:00 PM" in reply
        row = store.reminders()[0]
        assert row["due"] == datetime(2026, 12, 28, 17, tzinfo=tz).timestamp()
        store.delete("reminders", row["id"])


async def test_personality_is_saved_and_checked(site):
    buddy, port = site
    good = {"character": "pirate", "traits": ["funny", "wise"], "length": "brief", "own": "  Call me\nCaptain  "}
    assert (await request(port, "POST", "/account/personality", good))[0] == 200
    assert (await account(port))["personality"]["now"] == {**good, "own": "Call me Captain"}
    for bad in ({"character": "nobody"}, {"character": ["pirate"]}, {"traits": ["funny"] * 4}, {"traits": [["funny"]]}, {"traits": "funny"}, {"length": []}, {"own": "x" * 301}, {"own": 5}):
        assert (await request(port, "POST", "/account/personality", {**good, **bad}))[0] == 400, bad
    sam, theirs = await add(port, "Sam")
    assert (await account(port, theirs))["personality"]["now"] == personality.PLAIN
    await request(port, "POST", "/people/delete", {"id": sam})
    assert buddy.store._all("SELECT DISTINCT user FROM settings") == [{"user": 1}]


def test_personality_reaches_the_model_and_the_ready_made_answers(tmp_path):
    store = Store(tmp_path / "b.db")
    brain = Brain(store, url="http://x", model="m", name="Bud")
    asked = []

    def ask(messages, schema, temperature):
        asked.append(messages)
        return {"intent": "chat", "subject": "", "items": [], "list": "", "facts": [], "reply": "Pirate. Ahoy!", "thought": "", "face": "happy"}

    brain._ask = ask
    say = lambda text: brain.answer(store.add_message("me", text), datetime(2026, 12, 28, 14))["reply"]
    assert say("hello") == "Pirate. Ahoy!" and asked[-1][-1]["content"] == "hello" and "warm, playful" in asked[-1][0]["content"]
    assert say("set a timer for 5 minutes").startswith("Timer set.")
    store.set_setting("personality", json.dumps({"character": "pirate", "traits": ["gone"], "length": "brief", "own": "Call me Captain"}))
    store.delete("reminders", 1)
    assert say("ahoy") == "Ahoy!"  # without the label
    assert "pirate captain" in asked[-1][0]["content"] and "Call me Captain" in asked[-1][-1]["content"]
    openers = personality.CHARACTERS["pirate"][2]
    assert say("set a timer for 5 minutes").startswith(tuple(f"{o} Timer set." for o in openers))
    assert say("set a timer") == "Sure. For how long?"
    store.set_setting("personality", "broken")
    assert personality.read(store.setting("personality")) == personality.PLAIN


def test_every_personality_is_complete():
    for known in (personality.CHARACTERS, personality.TRAITS):
        for name, (label, manner, openers, sample) in known.items():
            assert " " in label and manner and openers and len(sample) < 200, name
            style = {**personality.PLAIN, **({"character": name} if known is personality.CHARACTERS else {"traits": [name]})}
            assert manner in personality.manner(style) and sample in personality.nudge(style) and personality.opener(style) in openers
