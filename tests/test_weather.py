import io
import json
import urllib.error
from datetime import datetime

import pytest
from test_accounts import add, body
from test_app import request, site  # noqa: F401

from buddy import weather as module
from buddy.brain import Brain
from buddy.store import Store
from buddy.weather import Weather, about_weather

KEY = "pirate-key-0123456789"
NOW = 1798135140  # Thursday, December 24, 2026, 12:59 PM in New York


def sky(**more):
    hour = lambda n: {"time": NOW + 60 + n * 3600, "summary": "Light Snow", "precipProbability": 0.81, "precipType": "snow", "temperature": 30.4 - n}
    day = lambda n: {"time": 1798088400 + n * 86400, "summary": "Snow until night.", "precipProbability": 0.5, "precipType": "none", "temperatureHigh": 40 + n,
                     "temperatureLow": 20.6, "sunriseTime": 1798114800 + n * 86400, "sunsetTime": 1798148400 + n * 86400}
    return {"timezone": "America/New_York", "currently": {"time": NOW, "summary": "Flurries", "temperature": 31.6, "apparentTemperature": 22.1, "humidity": 0.84,
                                                          "windSpeed": 6.7, "windGust": -999}, "minutely": {"summary": "Light snow for the hour."},
            "hourly": {"data": [hour(n) for n in range(48)]}, "daily": {"data": [day(n) for n in range(8)]},
            "alerts": [{"title": "Winter Storm Warning", "expires": 1798164081, "description": "Heavy\n\nsnow."}], **more}


class Net:
    def __init__(self):
        self.asked, self.fail = [], 0

    def __call__(self, url, data, key, timeout):
        self.asked.append(url)
        if "zippopotam" in url:
            if url.endswith("00000"):
                raise urllib.error.HTTPError(url, 404, "x", {}, io.BytesIO())
            return {"places": [{"place name": "New York City", "state abbreviation": "NY", "latitude": "40.7484", "longitude": "-73.9967"}]}
        if self.fail or KEY not in url:
            raise urllib.error.HTTPError(url, self.fail or 401, "x", {}, io.BytesIO())
        return sky()


@pytest.fixture
def net(monkeypatch):
    net = Net()
    monkeypatch.setattr(module, "_fetch", net)
    return net


@pytest.mark.parametrize("text, want", [
    ("what's the weather", True), ("will it rain tomorrow?", True), ("do I need an umbrella", True), ("is it cold outside", True), ("how hot will it be on Friday", True),
    ("what's the temperature outside?", True), ("any thunderstorms coming in the morning", True), ("what time is sunset", True),
    ("what's the temperature in the bedroom", False), ("is it cold in my office today", False), ("tell me a joke", False), ("what's the humidity in the basement", False), ("that's a cool trick", False)])
def test_what_counts_as_weather(text, want):
    assert about_weather(text) is want


def test_the_report():
    text = module._words(sky(), "New York City, NY")
    assert "Now: Flurries, 32 degrees, feels like 22, humidity 84%, wind 7 miles an hour\n" in text and "999" not in text
    assert "1 PM 30 degrees, Light Snow, 81% chance of snow; 3 PM 28 degrees" in text
    assert "Today, Thursday, December 24: Snow until night, high 40, low 21, 50% chance of rain or snow, sunrise 7:20 AM, sunset 4:40 PM" in text
    assert "\nTomorrow, Friday, December 25: " in text and "\nSaturday, December 26: " in text
    assert "Official alert: Winter Storm Warning, until Thursday 09 PM. Heavy snow." in text or "until Thursday 9 PM. Heavy snow." in text
    assert len(text) < 3000
    bare = {k: v for k, v in sky().items() if k in ("timezone", "currently", "daily")}
    assert "Today" in module._words(bare, "X")


async def test_settings(site, net, caplog):
    buddy, port = site
    save = lambda headers=None, **data: request(port, "POST", "/account/weather", {"zip": "10001", "on": True, "key": "", **data}, headers=headers)
    account = lambda headers=None: request(port, "GET", "/account", headers=headers)
    assert "needs a Pirate Weather key" in (await save())[1]
    assert "five digits" in (await save(zip="1234"))[1]
    assert "can't find" in (await save(zip="00000", key=KEY))[1]
    status, raw = await save(key="wrong-key-123")
    assert status == 400 and "doesn't accept" in raw and body((await account())[1])["weather"] == {"on": False, "zip": "", "place": "", "key": False}
    assert (await save(key=KEY))[0] == 200
    raw = (await account())[1]
    assert KEY not in raw and body(raw)["weather"] == {"on": True, "zip": "10001", "place": "New York City, NY", "key": True}
    assert "/40.75,-74.0?" in net.asked[-1]
    count = len(net.asked)
    assert (await save(on=False))[0] == 200 and len(net.asked) == count  # just the switch
    assert not buddy.hub.weather.on(buddy.store)
    _, sam = await add(port, "Sam")
    assert body((await account(sam))[1])["weather"] == {"on": False, "zip": "", "place": "", "key": True}
    assert (await save(sam, key=KEY))[0] == 403
    assert (await request(port, "POST", "/account/weather/key/delete", {}, headers=sam))[0] == 403
    assert (await save(sam))[0] == 200  # their own zip, with the shared key
    assert (await request(port, "POST", "/account/weather/key/delete", {}))[0] == 200
    assert body((await account(sam))[1])["weather"]["key"] is False
    assert KEY not in caplog.text


@pytest.fixture
def talk(tmp_path, net):
    store = Store(tmp_path / "b.db").view(1)
    weather = Weather(store)
    weather.save(store, "10001", True, KEY)
    weather._reports.clear()
    net.asked.clear()
    brain = Brain(store, None, name="Bud", weather=weather)
    brain.asked, brain.intent = [], "chat"

    def ask(messages, schema, temperature):
        if "intent" in schema["properties"]:
            brain.choices = schema["properties"]["intent"]["enum"]
            return {"intent": brain.intent, "subject": "", "items": [], "list": "", "facts": []}
        brain.asked.append(messages[0]["content"])
        return {"reply": f"ok {len(brain.asked)}", "thought": "", "face": "happy"}

    brain._ask = ask
    brain.say = lambda text: brain.answer(store.add_message("me", text), datetime(2026, 12, 24, 13))["reply"]
    return brain


def test_he_only_looks_when_it_comes_up(talk, net):
    talk.say("tell me a joke")
    assert net.asked == [] and "Flurries" not in talk.asked[-1] and "weather" in talk.choices
    talk.say("will it rain tomorrow?")
    assert len(net.asked) == 1 and "Flurries" in talk.asked[-1]
    talk.say("and on Saturday?")  # still about that, and still fresh
    assert len(net.asked) == 1 and "Flurries" in talk.asked[-1]
    talk.intent = "add_reminder"  # what a small model makes of these
    for text in ("and on Sunday?", "What about this weekend?", "tomorrow night?", "how about Friday"):
        assert talk.say(text).startswith("ok")
    assert talk.store.reminders() == []
    talk.say("remind me to call mom on Sunday")
    assert len(talk.store.reminders()) == 1
    talk.intent = "chat"
    talk._weather_at -= 700
    talk.say("tell me another joke")
    assert "Flurries" not in talk.asked[-1]
    talk.intent = "weather"
    talk.say("should I wear a coat?")
    assert "Flurries" in talk.asked[-1]


def test_when_it_fails_or_is_off(talk, net):
    net.fail = 429
    assert "used up" in talk.say("what's the weather?") and talk.asked == []
    talk._weather.save(talk.store, "10001", False, "")
    net.asked.clear()
    talk.say("what's the weather?")
    assert net.asked == [] and "switch on the weather in Settings" in talk.asked[-1] and "weather" not in talk.choices


def test_the_house_keeps_what_is_its(talk):
    class House:
        protect, asked = (), []

        def ask(self, request, changes):
            self.asked.append(request)
            return "It is 70.", True

        def would_touch(self, request):
            return None

        def names_protected(self, request):
            return False

    talk._link = House()
    say = lambda text: talk.answer({**talk.store.add_message("me", text), "home": True}, datetime(2026, 12, 24, 13))["reply"]
    assert say("what's the temperature outside?").startswith("ok") and House.asked == []
    assert say("what's the temperature in the bedroom?") == "It is 70."
    say("turn on the rain light")
    assert House.asked[-1] == "turn on the rain light"
