import io
import json
import urllib.error
from datetime import datetime

import pytest
from test_accounts import add, body
from test_app import request, site  # noqa: F401

from buddy import seerr as module
from buddy.brain import Brain
from buddy.films import _pick, _seasons, wants
from buddy.seerr import Seerr
from buddy.store import Store

EMAIL, PASSWORD = "bob@example.com", "seerr pässword"
URL = "http://10.0.0.5:5055"


def film(id, title, year, cast, votes=1000, **more):
    return {"id": id, "mediaType": "movie", "title": title, "releaseDate": f"{year}-05-01", "voteCount": votes, "credits": {"cast": [{"name": n} for n in cast]}, **more}


def show(id, name, year, cast, seasons, **more):
    return {"id": id, "mediaType": "tv", "name": name, "firstAirDate": f"{year}-05-01", "voteCount": 1000, "credits": {"cast": [{"name": n} for n in cast]},
            "seasons": [{"seasonNumber": n, "episodeCount": 8} for n in range(seasons + 1)], **more}


THINGS = [film(1, "Dune", 2021, ["Timothée Chalamet", "Rebecca Ferguson"], 9000), film(2, "Dune", 1984, ["Kyle MacLachlan", "Francesca Annis"], 2000), film(3, "Dune", 2003, ["Nobody"], 3),
          film(4, "Dune: Part Two", 2024, ["Timothée Chalamet"], 6000), film(5, "Heat", 1995, ["Al Pacino"], mediaInfo={"status": 5}), film(6, "Lights Out", 2016, ["Teresa Palmer"]),
          show(7, "Severance", 2022, ["Adam Scott"], 2), show(8, "Fargo", 2014, ["Allison Tolman"], 5, mediaInfo={"status": 4, "seasons": [{"seasonNumber": 1, "status": 5}],
               "requests": [{"status": 2, "is4k": False, "seasons": [{"seasonNumber": 2}]}, {"status": 3, "is4k": False, "seasons": [{"seasonNumber": 3}]}]}),
          film(9, "Up", 2009, ["Ed Asner"]), {"id": 50, "mediaType": "person", "name": "Kyle MacLachlan"}]


class Net:
    """Seerr, pretending."""

    def __init__(self):
        self.asked, self.sent, self.fail, self.status, self.new, self.now = [], [], None, 2, [], {}
        self.sessions, self.may, self.password, self.signed = set(), 32, PASSWORD, 0

    def __call__(self, url, cookie, data=None, timeout=15):
        self.asked.append((url, data))
        path = url.removeprefix(URL + "/api/v1")
        if path == url:
            raise OSError("nobody there")
        if path == "/status":
            return 200, {"version": "3"}, ""
        if path == "/auth/local":
            if data != {"email": EMAIL, "password": self.password}:
                raise self.error(403, "Access denied.")
            self.signed += 1
            self.sessions.add(f"sid={self.signed}")
            return 200, {}, f"sid={self.signed}"
        if cookie not in self.sessions:
            raise urllib.error.HTTPError("x", 403, "x", {}, io.BytesIO(b'{"status": 403, "error": "You do not have permission to access this endpoint"}'))
        if path == "/auth/me":
            return 200, {"displayName": "bob", "permissions": self.may}, ""
        if self.fail:
            raise self.error(*self.fail)
        if path == "/request":
            self.sent.append(data)
            return 201, {"status": self.status}, ""
        if path.startswith("/media?"):
            return 200, {"results": self.new}, ""
        if path.startswith("/search"):
            query = module.plain(urllib.parse.unquote(path.partition("query=")[2]).split(" year:")[0])
            return 200, {"results": [t for t in THINGS if query in module.plain(t.get("title") or t["name"])]}, ""
        if path.startswith("/person/50/"):
            return 200, {"cast": [t for t in THINGS if t["id"] == 2]}, ""
        return 200, next(({**t, **({"mediaInfo": self.now[t["id"]]} if t["id"] in self.now else {})} for t in THINGS if path.split("?")[0] == f"/{t['mediaType']}/{t['id']}"), {}), ""

    @staticmethod
    def error(code, message=""):
        return urllib.error.HTTPError("x", code, "x", {}, io.BytesIO(json.dumps({"message": message}).encode()))


@pytest.fixture
def net(monkeypatch):
    net = Net()
    monkeypatch.setattr(module, "_fetch", net)
    return net


@pytest.fixture
def talk(tmp_path, net):
    store = Store(tmp_path / "b.db").view(1)
    seerr = Seerr(store)
    seerr.save(URL, EMAIL, PASSWORD)
    brain = Brain(store, None, name="Bud", seerr=seerr)
    brain.read, brain.intent, brain.seerr = {}, "chat", seerr

    def ask(messages, schema, temperature):
        if "about" in schema["properties"]:
            return {"about": True, "kind": "", "title": "", "year": "", "actor": "", **brain.read}
        if "intent" in schema["properties"]:
            brain.choices = schema["properties"]["intent"]["enum"]
            return {"intent": brain.intent, "subject": "", "items": [], "list": "", "facts": []}
        brain.told = messages[0]["content"]
        return {"reply": f"chat {len(store.messages(99))}", "thought": "", "face": "happy"}

    def say(text, unsure=False, **read):
        brain.read = read
        return brain.answer({**store.add_message("me", text), "unsure": unsure}, datetime(2026, 12, 30, 13))["reply"]

    brain._ask, brain.say = ask, say
    return brain


@pytest.mark.parametrize("text, want", [
    ("find me the movie Dune", True), ("hey bob can you find me a movie?", True), ("get season 2 of Fargo", True), ("do we have the movie Heat?", True), ("is Heat on jellyfin", True),
    ("find me something funny", False), ("put the movie Alien on my watch list", False), ("remind me to get the movie tickets", False), ("I watched a movie", False), ("show me my reminders", False)])
def test_what_counts_as_wanting_one(text, want):
    assert wants(text) is want


def test_he_asks_which_one(talk, net):
    assert talk.say("Hey Bob, can you find me a movie?").startswith("Sure. What's the movie called?")
    assert talk.say("Dune", title="Dune") == ("I found a few: Dune, the 2021 movie with Timothée Chalamet; Dune, the 1984 movie with Kyle MacLachlan. Which one?")
    assert net.sent == []
    assert "requested Dune, the 1984 movie. I'll tell you when it's in Jellyfin." in talk.say("the one with Kyle MacLachlan")
    assert net.sent == [{"mediaType": "movie", "mediaId": 2}]


def test_nothing_is_requested_without_a_yes(talk, net):
    assert "Should I request it?" in talk.say("find me the movie Lights Out", about=False)  # even if the model doesn't get it
    assert "tell me the year" in talk.say("no")
    assert talk.say("never mind") == "Okay, never mind."
    assert talk.say("yes").startswith("chat")
    talk.say("find me the movie Lights Out", title="Lights Out")
    assert talk.say("what time is it?", about=False).startswith("chat")  # moved on
    assert talk.say("yes").startswith("chat")
    talk.say("find me the movie Lights Out", title="Lights Out")
    talk.drop()
    assert talk.say("yes").startswith("chat")
    talk.say("find me the movie Lights Out", title="Lights Out")
    talk._films._until -= 700
    assert talk.say("yes").startswith("chat") and net.sent == []
    talk.say("find me the movie Dune", title="Dune")
    assert talk.say("the first one", unsure=True).endswith("Should I request it?") and net.sent == []  # maybe misheard
    talk.say("yes")
    assert net.sent == [{"mediaType": "movie", "mediaId": 1}]


def test_more_clues(talk, net):
    talk.say("find me the movie Dune", title="Dune")
    assert "Dune: Part Two, the 2024 movie" in talk.say("no, Dune Part Two", title="Dune: Part Two")
    talk.say("no")
    assert "couldn't find “Blorp”. What else do you know" in talk.say("Blorp", title="Blorp")
    assert "Dune, the 1984 movie" in talk.say("find me a movie with Kyle MacLachlan", actor="Kyle MacLachlan")
    talk.drop()
    assert "Dune, the 1984 movie" in talk.say("get the movie Dune with Kyle MacLachlan", title="Dune", actor="Kyle MacLachlan")
    talk.drop()
    assert "the 1984 movie" in talk.say("find the movie Dune from 1984", title="Dune")
    talk.drop()
    assert "Up, the 2009 movie" in talk.say("get the movie Up", about=False)  # not an empty request
    assert "couldn't find" in talk.say("1990", about=False)
    talk.drop()
    talk.say("find me a movie")
    assert "What's it called" in talk.say("hmm yes well a good one", title="Titanic")  # copied from the examples
    assert net.sent == []


def test_he_listens_for_the_answer(talk):
    asks = lambda text, **read: talk.say(text, **read) and talk.last
    answer = talk.answer

    def remember(*a):
        got = answer(*a)
        talk.last = got["asks"]
        return got

    talk.answer = remember
    assert asks("find me a movie") is True  # "...The year or who's in it helps too."
    assert asks("Lights Out", title="Lights Out") is True
    assert asks("no") is True  # "...tell me the year"
    assert asks("never mind") is False
    assert asks("hello", about=False) is False


def test_their_own_name_for_the_library(talk, net):
    assert "It's in Jellyfin." in talk.say("do we have the movie Heat?", title="Heat")
    talk.seerr.save(URL, EMAIL, "", "myFlix")
    for text in ("is Heat on myFlix?", "do we have Heat on my flicks", "Is Heat on My Flix?"):
        assert "you already have Heat, the 1995 movie with Al Pacino. It's in myFlix." in talk.say(text, title="Heat"), text
    talk.say("add the movie Lights Out to myflix", about=False)  # the title is only "Lights Out"
    assert "I'll tell you when it's in myFlix" in talk.say("yes")
    talk.say("hello", about=False)
    assert "myFlix library" in talk.told and "Jellyfin" not in talk.told


def test_seasons(talk, net):
    assert "Is that the one?" in talk.say("find me the show Severance", title="Severance")
    assert "has 2 seasons. Do you want" in talk.say("yes")
    assert "Which seasons?" in talk.say("hmm")
    assert "every season" in talk.say("all of them")
    assert net.sent.pop() == {"mediaType": "tv", "mediaId": 7, "seasons": [1, 2]}
    talk.say("get season 2 of Severance", title="Severance")
    assert "season 2." in talk.say("yes please")
    assert net.sent.pop()["seasons"] == [2]
    # The first is here, the second is on its way, and the third was declined once.
    talk.say("find me the show Fargo", title="Fargo")
    assert "has 3 seasons that you don't have yet" in talk.say("yep")
    assert "you already do. You could still get seasons 3, 4 and 5" in talk.say("the first one")
    talk.say("all of them")
    assert net.sent.pop()["seasons"] == [3, 4, 5]


def test_reading_seasons():
    item = {"seasons": [1, 2, 3, 4, 5], "missing": [2, 3, 4, 5]}
    for text, want in (("all of them", [2, 3, 4, 5]), ("the latest", [5]), ("season three", [3]), ("1 and 3", [1, 3]), ("two through four", [2, 3, 4]), ("the first two", [1, 2]),
                       ("season 2 of 24", [2]), ("the second one", [2]), ("seasons 2, 3 and 4", [2, 3, 4]), ("what's the weather", None)):
        assert _seasons(text, item) == want, text


def test_picking():
    a, b, c = ({"kind": k, "id": i, "title": t, "year": y, "cast": who} for i, (k, t, y, who) in enumerate(
        [("movie", "Toy Story", 1995, ["Tom Hanks"]), ("movie", "Toy Story 2", 1999, ["Joan Cusack"]), ("tv", "Toy Story", 2001, ["Someone Else"])]))
    for text, want in (("the first one", a), ("number two", b), ("2", b), ("the last one", c), ("the 1999 one", b), ("1995 please", a), ("the newest", c), ("the original", a), ("the show", c),
                       ("Toy Story 2", b), ("the one with Joan Cusack in it", b), ("Toy Story", None), ("Toy Story 3", None), ("the movie", None), ("hmm", None), ("0", None), ("the ninth", None)):
        assert _pick(text, [a, b, c]) is want, text


def test_what_is_already_there_or_goes_wrong(talk, net):
    assert "you already have Heat" in talk.say("do we have the movie Heat?", title="Heat")
    for fail, tell in (((409, "Request for this media already exists."), "already been requested"), ((403, "Movie Quota exceeded."), "too many requests"),
                       ((403, "This media is blocklisted."), "blocklist"), ((403, "You do not have permission to make movie requests."), "not allowed to request"), ((500, ""), "had a problem")):
        net.fail = None
        talk.say("find me the movie Lights Out", title="Lights Out")
        net.fail = fail
        assert tell in talk.say("yes")
    net.fail, net.status = None, 1
    talk.say("find me the movie Lights Out", title="Lights Out")
    assert "approve it first" in talk.say("yes")


def test_the_model_can_spot_it_too_and_only_when_connected(talk, net):
    talk.intent = "find_media"
    assert "Is that the one?" in talk.say("can you get Severance for me", title="Severance")
    assert "find_media" in talk.choices
    talk.intent = "chat"
    talk.say("hello", about=False)
    assert "You can request movies" in talk.told
    talk.seerr.forget()
    count = len(net.asked)
    assert talk.say("find me the movie Dune", title="Dune").startswith("chat")
    assert "find_media" not in talk.choices and "never say you did" in talk.told and len(net.asked) == count


def test_a_yes_for_a_movie_is_not_for_the_house(talk, net):
    talk._confirm = "unlock the door"
    talk.say("find me the movie Lights Out", title="Lights Out")
    assert talk._confirm is None


def test_he_signs_in_again_when_the_session_ends(talk, net):
    talk.say("find me the movie Lights Out", title="Lights Out")
    assert net.signed == 1  # one session for everything
    net.sessions.clear()
    assert "requested Lights Out" in talk.say("yes") and net.signed == 2 and len(net.sent) == 1
    net.sessions.clear()
    net.password = "changed"
    assert "doesn't let me sign in" in talk.say("find me the movie Lights Out", title="Lights Out")


async def test_settings(site, net, caplog):
    buddy, port = site
    save = lambda headers=None, **data: request(port, "POST", "/links/seerr", {"url": URL, "email": EMAIL, "password": "", "library": "", **data}, headers=headers)
    account = lambda headers=None: request(port, "GET", "/account", headers=headers)
    assert "Type the password" in (await save())[1]
    assert "not the name" in (await save(email="bob", password=PASSWORD))[1]
    assert "didn't accept" in (await save(password="wrong"))[1]
    net.asked.clear()
    assert "couldn't reach" in (await save(url="http://10.0.0.9:1", password=PASSWORD))[1] and not any(data for _, data in net.asked)  # it only goes to a Seerr
    assert "not localhost" in (await save(url="localhost", password=PASSWORD))[1]
    net.may = 0
    assert "bob isn't allowed to request" in (await save(password=PASSWORD))[1]
    assert body((await account())[1])["movies"] is False
    net.may = 32 | 128
    assert (await save(password=PASSWORD))[0] == 200 and body((await account())[1])["links"]["seerr"]["waits"] == []
    net.may = 32 | 256
    assert (await save())[0] == 200 and body((await account())[1])["links"]["seerr"]["waits"] == ["shows"]
    net.may = 32
    assert (await save())[0] == 200
    raw = (await account())[1]
    assert "seerr p" not in raw and body(raw)["links"]["seerr"] == {"url": URL, "email": EMAIL, "name": "bob", "waits": ["movies", "shows"], "library": "", "password": True} and body(raw)["movies"] is True
    assert "Type the password" in (await save(url="http://10.0.0.6:5055"))[1] and "Type the password" in (await save(email="al@example.com"))[1]
    assert (await save(library="x" * 41))[0] == 400 and (await save(library="a\n{b}"))[0] == 400
    assert (await save(library=" myFlix "))[0] == 200 and buddy.hub.seerr.library() == "myFlix"
    _, sam = await add(port, "Sam")
    raw = (await account(sam))[1]
    assert body(raw)["links"] is None and body(raw)["movies"] is True and "10.0.0.5" not in raw and EMAIL not in raw
    for path in ("seerr", "seerr/delete", "mail", "mail/delete", "mail/test", "nothing"):
        assert (await request(port, "POST", "/links/" + path, {}, headers=sam))[0] == 403
    assert (await request(port, "POST", "/links/seerr/delete", {}))[0] == 200
    assert body((await account())[1])["movies"] is False and "seerr p" not in caplog.text and EMAIL not in caplog.text
