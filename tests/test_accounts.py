import asyncio
import json
import re
import sqlite3
import time

import pytest
from test_app import COOKIE, request, site, until  # noqa: F401

from buddy import accounts as module
from buddy.accounts import Accounts, Refused
from buddy.store import Store

PASSWORD = "battery staple"


def body(raw):
    return json.loads(raw.split("\r\n\r\n", 1)[1])


def cookie(raw):
    return {"Cookie": re.search(r"Set-Cookie: ([^;]+)", raw)[1]}


async def add(port, name, permissions=()):
    """A new person: their id and their cookie."""
    assert (await request(port, "POST", "/people", {"name": name, "password": PASSWORD, "permissions": list(permissions)}))[0] == 200
    status, raw = await request(port, "POST", "/login", {"name": name, "password": PASSWORD, "remember": True}, headers={})
    assert status == 200
    return body((await request(port, "GET", "/account", headers=cookie(raw)))[1])["id"], cookie(raw)


async def make_key(port, permissions=(), headers=None):
    status, raw = await request(port, "POST", "/account/keys", {"name": "desk", "permissions": list(permissions)}, headers=headers)
    assert status == 200
    return {"Authorization": "Bearer " + body(raw)["key"]}


async def test_nothing_works_signed_out(site):
    buddy, port = site
    for headers in ({}, {"Cookie": "bob_session=wrong"}, {"Authorization": "Bearer bob_wrong"}):
        status, raw = await request(port, "GET", "/", headers=headers)
        assert status == 200 and 'data-mode="login"' in raw and "/events" not in raw
        for method, path in [("GET", "/events"), ("GET", "/account"), ("GET", "/voice/1/0"), ("GET", "/show.js"), ("GET", "/wake"), ("GET", "/api/v1/me"),
                             ("GET", "/api/v1/events"), ("POST", "/send"), ("POST", "/delete"), ("POST", "/listen"), ("POST", "/people"),
                             ("POST", "/account/keys"), ("POST", "/account/email"), ("POST", "/account/codes"), ("POST", "/people/door"), ("POST", "/api/v1/ask"), ("POST", "/api/v1/listen"), ("GET", "/api/v1/wake"), ("GET", "/nope")]:
            assert (await request(port, method, path, {"text": "x"}, headers=headers))[0] == 401, path
    assert buddy.store.messages(9) == []


async def test_cookies(site):
    _, port = site
    good = {"name": " AL ", "password": "correct horse", "remember": True}
    _, raw = await request(port, "POST", "/login", good, headers={"Origin": "https://bob.mine.org"})
    assert re.search(r"Set-Cookie: __Host-bob=\S+; Path=/; HttpOnly; SameSite=Lax; Secure; Max-Age=7776000", raw)
    status, page = await request(port, "GET", "/", headers=cookie(raw))
    assert "/events" in page and "Max-Age=7776000" in page  # each visit starts the 90 days again
    _, raw = await request(port, "POST", "/login", {**good, "remember": False}, headers={"Origin": "http://bob.local"})
    assert "Set-Cookie: bob_session=" in raw and "HttpOnly" in raw and "Max-Age" not in raw and "Secure" not in raw
    assert "Set-Cookie" not in (await request(port, "GET", "/", headers=cookie(raw)))[1]
    assert (await request(port, "POST", "/logout", {}, headers=cookie(raw)))[0] == 200
    assert (await request(port, "GET", "/account", headers=cookie(raw)))[0] == 401
    assert (await request(port, "GET", "/account"))[0] == 200


async def test_guessing_is_slowed_down(site):
    buddy, port = site
    got = await asyncio.gather(*(request(port, "POST", "/login", {"name": "al", "password": f"wrong {n}"}, headers={}) for n in range(5)))
    assert [status for status, _ in got] == [403] * 5
    assert (await request(port, "POST", "/login", {"name": "Al", "password": "correct horse"}, headers={}))[0] == 429
    assert (await request(port, "GET", "/account"))[0] == 200  # already signed in: not affected
    unknown = await request(port, "POST", "/login", {"name": "ghost", "password": "wrong"}, headers={})
    assert body(unknown[1]) == body(got[0][1])  # doesn't reveal which names exist


async def test_people_only_see_their_own(site):
    buddy, port = site
    mine = buddy.store.add_message("buddy", "secret plans")["id"]
    buddy.store.add_fact("The user likes tea")
    buddy.store.add_item("shopping", "milk")
    buddy.store.add_reminder("eat", 9)
    user, sam = await add(port, "Sam")
    theirs = buddy.hub.buddy(user)
    assert theirs.state() == {"facts": [], "reminders": [], "items": []} and theirs.snapshot()["history"] == []
    assert (await request(port, "GET", f"/voice/{mine}/0", headers=sam))[0] == 404
    for table in ("facts", "reminders", "items"):
        await request(port, "POST", "/delete", {"table": table, "id": 1}, headers=sam)
    assert all(buddy.state().values())
    await request(port, "POST", "/send", {"text": "hello"}, headers=sam)
    await until(lambda: len(theirs.store.messages(9)) == 2)
    assert len(buddy.store.messages(9)) == 1


async def test_only_admins_manage_people(site):
    buddy, port = site
    user, sam = await add(port, "Sam")
    assert body((await request(port, "GET", "/account", headers=sam))[1])["people"] is None
    for path, data in [("/people", {"name": "Eve", "password": PASSWORD}), ("/people/change", {"id": user, "admin": True}),
                       ("/people/change", {"id": 1, "password": PASSWORD}), ("/people/delete", {"id": 1}), ("/account/keys", {"name": "x"}),
                       ("/people/email", {"id": 1, "email": "eve@example.com"}), ("/people/codes", {"on": True}), ("/people/door", {"on": True}), ("/people/unblock", {"address": "x"})]:
        assert (await request(port, "POST", path, data, headers=sam))[0] == 403, path
    for path, data, status in [("/people/delete", {"id": 1}, 409), ("/people/change", {"id": 1, "admin": False}, 409), ("/people", {"name": "sAm", "password": PASSWORD}, 409),
                               ("/people", {"name": "Eve", "password": "short"}, 400), ("/people", {"name": "<b>", "password": PASSWORD}, 400),
                               ("/people/change", {"id": user, "permissions": ["root"]}, 400), ("/people/change", {"id": 99, "admin": True}, 404)]:
        assert (await request(port, "POST", path, data))[0] == status, path
    assert (await request(port, "POST", "/people/change", {"id": user, "password": "a new password"}))[0] == 200
    assert (await request(port, "GET", "/account", headers=sam))[0] == 401
    buddy.hub.buddy(user).store.add_fact("The user likes jam")
    await request(port, "POST", "/people/delete", {"id": user})
    assert buddy.store.view(user).facts() == [] and len(buddy.hub.accounts.people()) == 1


async def test_home_permission_is_checked_when_it_is_used(site):
    buddy, port = site
    user, sam = await add(port, "Sam")
    seen = []
    brain = buddy.hub.buddy(user).brain
    answer = brain.answer
    brain.answer = lambda message, now: seen.append(message["home"]) or answer(message, now)

    async def say():
        count = len(seen)
        await request(port, "POST", "/send", {"text": "lights"}, headers=sam)
        await until(lambda: len(seen) > count)

    await say()
    await request(port, "POST", "/people/change", {"id": user, "permissions": ["home"]})
    await say()
    await request(port, "POST", "/people/change", {"id": user, "permissions": []})
    await say()
    assert seen == [False, True, False]


async def test_device_keys(site):
    buddy, port = site
    key, plain = await make_key(port, ["home"]), await make_key(port)
    assert body((await request(port, "GET", "/api/v1/me", headers=key))[1])["permissions"] == ["home"]
    assert body((await request(port, "GET", "/api/v1/me", headers=plain))[1])["permissions"] == []
    got = body((await request(port, "POST", "/api/v1/ask", {"text": "hi"}, headers=key))[1])
    assert (got["ok"], got["reply"], got["face"]) == (True, "you said hi", "happy")
    assert (await request(port, "GET", f"/api/v1/voice/{got['id']}/0", headers=key))[0] == 200
    assert (await request(port, "POST", "/api/v1/listen", b"ab", ctype="application/octet-stream", headers=key))[0] == 200
    assert body((await request(port, "POST", "/api/v1/ask", {"text": "boom"}, headers=key))[1])["ok"] is False
    # Keys only work for the API, and cookies only for the page.
    for path in ("/account", "/events", "/show.js"):
        assert (await request(port, "GET", path, headers=key))[0] == 401
    assert (await request(port, "GET", "/api/v1/me"))[0] == 401
    for path in ("/api/v1/people", "/api/v1/account/keys", "/api/v1/delete", "/api/v1/logout"):
        assert (await request(port, "POST", path, {}, headers=key))[0] == 404
    raw = buddy.store._all("SELECT * FROM keys")
    assert key["Authorization"].split()[1] not in str(raw)
    await request(port, "POST", "/account/keys/delete", {"id": 1})
    assert (await request(port, "GET", "/api/v1/me", headers=key))[0] == 401


async def test_a_key_never_outranks_its_owner(site):
    _, port = site
    user, sam = await add(port, "Sam", ["devices"])
    assert (await request(port, "POST", "/account/keys", {"name": "x", "permissions": ["home"]}, headers=sam))[0] == 403
    await request(port, "POST", "/people/change", {"id": user, "permissions": ["home", "devices"]})
    key = await make_key(port, ["home"], headers=sam)
    await request(port, "POST", "/people/change", {"id": user, "permissions": ["devices"]})
    assert body((await request(port, "GET", "/api/v1/me", headers=key))[1])["permissions"] == []
    await request(port, "POST", "/people/change", {"id": user, "permissions": []})
    assert (await request(port, "GET", "/api/v1/me", headers=key))[0] == 401


async def test_live_updates_are_trimmed_for_devices_and_stop_when_removed(site):
    buddy, port = site
    buddy.store.add_fact("The user likes tea")
    key = await make_key(port)
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(f"GET /api/v1/events HTTP/1.1\r\nHost: bob\r\nAuthorization: {key['Authorization']}\r\n\r\n".encode())
    await until(lambda: buddy.hub.web._clients)
    await request(port, "POST", "/send", {"text": "hi"})
    await until(lambda: len(buddy.store.messages(9)) == 2 and not buddy._busy)
    await request(port, "POST", "/account/keys/delete", {"id": 1})
    raw = (await asyncio.wait_for(reader.read(), 5)).decode()
    writer.close()
    assert "you said hi" in raw and "event: face" in raw
    assert "tea" not in raw and "event: state" not in raw and "event: thought" not in raw


async def test_password_change_signs_out_other_browsers(site):
    _, port = site
    _, raw = await request(port, "POST", "/login", {"name": "al", "password": "correct horse"}, headers={})
    assert (await request(port, "POST", "/account/password", {"old": "nope", "new": PASSWORD}))[0] == 403
    assert (await request(port, "POST", "/account/password", {"old": "correct horse", "new": PASSWORD}))[0] == 200
    assert (await request(port, "GET", "/account", headers=cookie(raw)))[0] == 401
    assert (await request(port, "GET", "/account"))[0] == 200


def test_setup_needs_the_code_and_happens_once(tmp_path):
    accounts = Accounts(Store(tmp_path / "b.db"))
    code = accounts.setup_code
    with pytest.raises(Refused):
        accounts.setup("guess", "Eve", PASSWORD, "")
    assert accounts.empty()
    assert accounts.by_session(accounts.setup(code, "Al", PASSWORD, "")).admin
    with pytest.raises(Refused):
        accounts.setup(code, "Eve", PASSWORD, "")
    assert Accounts(accounts._store).setup_code == ""


def test_sessions_run_out(tmp_path, monkeypatch):
    accounts = Accounts(Store(tmp_path / "b.db"))
    long = accounts.setup(accounts.setup_code, "Al", PASSWORD, "")
    short = accounts.start(accounts.check("al", PASSWORD, ""), False)
    now = time.time()
    monkeypatch.setattr(module.time, "time", lambda: now + 86400)
    assert accounts.by_session(short) is None and accounts.by_session(long)
    monkeypatch.setattr(module.time, "time", lambda: now + 86400 + 89 * 86400)
    assert accounts.by_session(long)
    monkeypatch.setattr(module.time, "time", lambda: now + 200 * 86400 + 86400)
    assert accounts.by_session(long) is None


def test_old_memory_goes_to_the_first_account(tmp_path):
    path = tmp_path / "buddy.db"
    db = sqlite3.connect(path)
    db.executescript("""CREATE TABLE messages (id INTEGER PRIMARY KEY, who TEXT NOT NULL, text TEXT NOT NULL, at INTEGER NOT NULL);
                        CREATE TABLE facts (id INTEGER PRIMARY KEY, text TEXT NOT NULL, at INTEGER NOT NULL);
                        INSERT INTO messages VALUES (7, 'me', 'hi', 1); INSERT INTO facts VALUES (1, 'The user likes tea', 1);""")
    db.close()
    for _ in range(2):
        store = Store(path)
        assert [m["id"] for m in store.messages(9)] == [7] and len(store.facts()) == 1
        assert store.view(2).messages(9) == [] == store.view(2).facts()
    copy = sqlite3.connect(tmp_path / "buddy-before-accounts.db")
    assert copy.execute("SELECT text FROM messages").fetchall() == [("hi",)]
