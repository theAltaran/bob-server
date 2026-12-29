import asyncio

import pytest
from test_accounts import body, make_key
from test_app import request, site, until  # noqa: F401

from buddy import VERSION, battery

np = pytest.importorskip("numpy")
from test_box import desk, speak  # noqa: E402, F401


def test_percent():
    assert [battery.percent(mv) for mv in (0, 2600, 3400, 3840, 4160, 4300)] == [None, 0, 0, 50, 100, 100]
    levels = [battery.percent(mv) for mv in range(3300, 4300)]
    assert levels == sorted(levels)


@pytest.mark.parametrize("text", ["What's your battery level?", "How's your battery?", "how much battery do you have left", "Battery level", "are you low on battery?",
                                  "How charged are you?", "Hey Bob, what percentage is your battery at right now?", "what's cyd-1's battery at?", "show me the battery", "are you charging?"])
def test_questions_about_boB(text):
    assert battery.asked(text, ["cyd-1"])


@pytest.mark.parametrize("text", ["batteries", "Add batteries to my shopping list", "what's the battery level of the bedroom sensor", "how are you?", "what's my phone battery?",
                                  "remind me to charge the drill battery", "I need batteries", "what's cyd-2's battery?", "how much power do you have"])
def test_other_things(text):
    assert not battery.asked(text, ["cyd-1"])


def test_answers():
    here = {"name": "cyd-1", "percent": 75, "on": True, "here": True}
    away = {"name": "kitchen", "percent": 15, "on": True, "here": False}
    say = lambda text, *boxes: battery.answer(text, list(boxes))[0]
    assert say("how's your battery", here, away) == "My battery is at about 75%."
    assert say("how are the batteries", here, away) == "My battery is at about 75%. kitchen is at about 15%. It needs plugging in soon."
    assert say("what's the kitchen's battery", here, away).startswith("kitchen is at about 15%")
    assert "when I last heard from it" in say("battery level", {**away, "on": False})
    assert "no battery" in say("battery level", {**away, "percent": None})
    assert "can't tell" in say("are you charging", here)
    assert "version 0.6" in say("battery level")


async def test_a_box_reports_and_shows_it(desk, monkeypatch):  # noqa: F811
    buddy, port, box = desk
    monkeypatch.setattr(buddy.hub.ears, "hear", lambda samples: ("How's your battery?", True), raising=False)
    account = lambda: request(port, "GET", "/account")
    box.send(b'{"t":"hello","version":"%s"}' % VERSION.encode(), 1)
    await until(lambda: buddy.hub.boxes_known())
    assert body((await account())[1])["boxes"][0]["battery"] is None
    for mv in (b"true", b"-5", b"99999", b'"x"', b"null"):
        box.send(b'{"t":"battery","mv":' + mv + b"}", 1)
    for mv in (3840, 3840, 3500):  # one dip doesn't count
        box.send(b'{"t":"battery","mv":%d}' % mv, 1)
    await until(lambda: len(next(iter(buddy.hub._batteries.values()), [[]])[0]) == 3)
    got = body((await account())[1])["boxes"][0]
    assert (got["battery"]["percent"], got["battery"]["volts"], got["on"]) == (50, 3.84, True)
    box.tap()
    await until(lambda: box.states() == ["listening"])
    await speak(box)
    await until(lambda: any(t["t"] == "battery" for t in box.told))
    assert [t["percent"] for t in box.told if t["t"] == "battery"] == [50]
    box.writer.close()
    for _ in range(50):
        await asyncio.sleep(0.05)
        got = body((await account())[1])["boxes"][0]
        if not got["on"]:
            break
    assert got["battery"]["percent"] == 50 and not got["on"]


async def test_nobody_sees_another_persons(desk):  # noqa: F811
    buddy, port, box = desk
    box.send(b'{"t":"battery","mv":3840}', 1)
    await until(lambda: buddy.hub._batteries)
    from buddy.accounts import Who
    assert buddy.hub._levels(Who(999, "sam", False, frozenset(), "x")) == []
