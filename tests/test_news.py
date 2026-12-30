"""What boB says of his own accord, the good morning briefing, and what the Android app fetches."""
import io
import json
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
import test_weather
from test_accounts import add, body
from test_app import request, site, until  # noqa: F401
from test_films import net, talk  # noqa: F401

from buddy import seerr as module
from buddy import weather
from buddy.briefing import wanted
from buddy.weather import Weather

HERE = datetime(2026, 12, 24, 8, 30, tzinfo=ZoneInfo("America/New_York"))


def test_a_movie_is_told_once(talk, net):
    talk.say("find me the movie Lights Out", title="Lights Out")
    talk.say("yes")
    assert talk.seerr.arrived() == []
    net.now[6] = {"status": 3}
    assert talk.seerr.arrived() == []
    # Someone else asks for the same one: they hear it too.
    talk._films._user = 2
    assert "already been requested. I'll tell you when it's in Jellyfin." in talk.say("get the movie Lights Out", title="Lights Out")
    net.fail = (500, "")
    net.now[6] = {"status": 5}
    assert talk.seerr.arrived() == []
    net.fail = None
    assert talk.seerr.arrived() == [(1, "Good news! Lights Out is ready to watch in Jellyfin."), (2, "Good news! Lights Out is ready to watch in Jellyfin.")]
    count = len(net.asked)
    assert talk.seerr.arrived() == [] and len(net.asked) == count


def test_seasons_arrive_one_by_one(talk, net, monkeypatch):
    talk.say("find me the show Severance", title="Severance")
    talk.say("yes")
    talk.say("all of them")
    net.now[7] = {"status": 4, "seasons": [{"seasonNumber": 1, "status": 5}, {"seasonNumber": 2, "status": 4}]}
    assert talk.seerr.arrived() == [(1, "Good news! Season 1 of Severance is ready to watch in Jellyfin.")]
    assert talk.seerr.arrived() == []  # the second may still be downloading
    later = time.time() + 7 * 3600
    monkeypatch.setattr(module.time, "time", lambda: later)
    assert talk.seerr.arrived() == [(1, "The first episodes of season 2 of Severance are in Jellyfin. The rest will follow.")]
    assert talk.seerr.arrived() == []
    net.now[7]["seasons"][1]["status"] = 5
    assert talk.seerr.arrived() == [(1, "Good news! Season 2 of Severance is ready to watch in Jellyfin.")]


def test_a_request_that_was_turned_down(talk, net):
    talk.say("find me the movie Lights Out", title="Lights Out")
    talk.say("yes")
    net.now[6] = {"status": 1, "requests": [{"status": 3}, {"status": 1}]}  # an old one was, this one still waits
    assert talk.seerr.arrived() == []
    net.now[6]["requests"].pop()
    assert talk.seerr.arrived() == [(1, "Lights Out won't be coming: the request was turned down in Seerr.")]


@pytest.mark.parametrize("text, want", [
    ("Hey Bob, good morning", True), ("good morning!", True), ("Good morning Bob.", True), ("morning briefing please", True), ("give me my daily briefing", True),
    ("good morning, what's new today?", True), ("Good morning, turn on the lights", False), ("good morning, what's the weather", False),
    ("remind me to say good morning", False), ("find me the movie Good Morning Vietnam", False), ("it was a good morning", False), ("good night", False)])
def test_what_counts_as_good_morning(text, want):
    assert wanted(text) is want


def test_the_briefing(talk, net, monkeypatch):
    sky = test_weather.Net()
    monkeypatch.setattr(weather, "_fetch", sky)
    say = lambda text="Hey Bob, good morning": talk.answer({**talk.store.add_message("me", text)}, HERE)
    ago = lambda **t: (datetime.now(timezone.utc) - timedelta(**t)).isoformat().replace("+00:00", "Z")
    assert say()["reply"] == "Good morning! It's Thursday. No reminders today. Nothing new in Jellyfin."
    talk._weather = Weather(talk.store)
    talk._weather.save(talk.store, "10001", True, test_weather.KEY)
    talk.store.add_fact("The user's name is Al")
    for name, hours in (("call mom", 8), ("not today", 20)):
        talk.store.add_reminder(name, int((HERE + timedelta(hours=hours)).timestamp()))
    net.new = [{"mediaType": k, "tmdbId": n, "mediaAddedAt": ago(hours=h)} for k, n, h in (("movie", 5, 1), ("tv", 7, 2), ("movie", 1, 90))]
    talk.say("find me a movie")
    got = say()
    assert got["reply"] == ("Good morning, Al! It's Thursday. It's 32 degrees in New York City: flurries. Today has a high of 40 and a low of 21, and a 50% chance of rain or snow. "
                            "Careful, there's an official alert: Winter Storm Warning. You have 1 reminder today: call mom at 4:30 PM. New in Jellyfin: Heat and Severance.")
    assert not got["asks"] and not talk._films.waiting()
    talk.store.set_setting("briefed", str(int(time.time() - 4 * 86400)))  # away for a few days
    assert "Heat, Severance and Dune." in say()["reply"]
    sky.fail, net.fail = 500, (500, "")
    talk._weather._reports.clear()
    assert "couldn't get the weather just now. You have" in (reply := say()["reply"]) and "couldn't check what's new" in reply


async def test_news_reaches_the_page_and_the_app(site, monkeypatch):
    buddy, port = site
    _, sam = await add(port, "Sam")
    buddy.store.add_reminder("eat", 9999999999)
    told = []
    buddy.broadcast = lambda event, data: told.append((event, data))
    for hour, aloud in ((12, True), (23, False)):
        monkeypatch.setattr(buddy, "now", lambda: HERE.replace(hour=hour))
        buddy.tell("Dune is ready.")
        assert next(d for e, d in reversed(told) if e == "msg")["aloud"] is aloud
    get = lambda headers=None: request(port, "GET", "/upcoming", headers=headers)
    mine, theirs = body((await get())[1]), body((await get(sam))[1])
    assert [r["text"] for r in mine["reminders"]] == ["eat"] and [n["text"] for n in mine["news"]] == ["Dune is ready."] * 2
    assert theirs["reminders"] == theirs["news"] == [] and theirs["user"] != mine["user"]
    assert (await get({}))[0] == 401
