"""Codes by email: signing in on a new browser, a forgotten password, confirming an address, and signing up."""
import re

import pytest
from test_accounts import PASSWORD, add, body, cookie
from test_app import request, site, until  # noqa: F401

from buddy import letters
from buddy import signin as module
from buddy.mail import MailError

MINE = "correct horse"


class Post:
    """Reads the mail, pretending."""

    def __init__(self, hub, port):
        self.hub, self.port, self.sent, self.broken = hub, port, [], False
        hub.mail.on, hub.mail.send = lambda: True, self.send

    def send(self, to, letter):
        if self.broken:
            raise MailError("no")
        self.sent.append((to, letter))

    def code(self):
        return re.search(r"\b(\d{3}) (\d{3})\b", self.sent[-1][1].text).expand(r"\1\2")

    async def ask(self, path, headers=None, **data):
        status, raw = await request(self.port, "POST", path, data, headers=headers)
        return status, body(raw), raw

    async def login(self, name="al", password=MINE, known="", remember=True):
        return await self.ask("/login", {"Cookie": known} if known else {}, name=name, password=password, remember=remember)

    async def confirm(self, address="al@example.com", password=MINE, headers=None):
        status, got, _ = await self.ask("/account/email", headers, email=address, password=password)
        assert status == 200, got
        assert (await self.ask("/account/email/confirm", headers, ticket=got["ticket"], code=self.code()))[0] == 200

    async def codes_on(self):
        await self.confirm()
        return (await self.ask("/account/codes", on=True, password=MINE))[1]["backups"]

    async def account(self, headers=None):
        return body((await request(self.port, "GET", "/account", headers=headers))[1])


@pytest.fixture
async def post(site):
    buddy, port = site
    post = Post(buddy.hub, port)
    post.buddy = buddy
    buddy.store.view(0).set_setting("codes", "off")  # the default has a test of its own
    return post


def known(raw):
    return re.search(r"Set-Cookie: (bob_known=[^;]+); Path=/; HttpOnly; SameSite=Lax; Max-Age=7776000", raw)[1]


async def test_confirming_an_address(post):
    assert (await post.ask("/account/email", email="al@example.com", password="nope"))[0] == 403
    assert (await post.ask("/account/email", email="al", password=MINE))[0] == 400
    _, got, _ = await post.ask("/account/email", email="al@example.com", password=MINE)
    assert (await post.ask("/account/email/confirm", ticket=got["ticket"], code="nope"))[0] == 403
    assert (await post.account())["email"]["address"] == "" and post.buddy.hub.snapshot(post.hub.accounts.by_session(cookie_token()))["wants_email"]
    _, sam = await add_with(post, "Sam", "sam@example.com")
    assert (await post.ask("/account/email/confirm", sam, ticket=got["ticket"], code=post.code()))[0] == 403  # someone else's ticket
    assert (await post.ask("/account/email/confirm", ticket=got["ticket"], code=post.code()))[0] == 200
    mine = (await post.account())["email"]
    assert (mine["address"], mine["confirmed"], mine["codes"]) == ("al@example.com", True, False)
    assert (await post.ask("/account/email", sam, email="AL@example.com", password=PASSWORD))[0] == 409
    await post.confirm("new@example.com")
    await until(lambda: post.sent[-1][0] == "al@example.com")  # the old address hears about it
    assert "was changed" in post.sent[-1][1].subject


def cookie_token():
    from test_app import COOKIE
    return COOKIE["Cookie"].partition("=")[2]


async def add_with(post, name, email):
    status, got, _ = await post.ask("/people", name=name, password=PASSWORD, permissions=[], email=email)
    assert status == 200, got
    raw = (await post.login(name, PASSWORD))[2]
    return (await post.account(cookie(raw)))["id"], cookie(raw)


async def test_new_browsers_need_a_code(post):
    assert (await post.ask("/account/codes", on=True, password=MINE))[0] == 409  # no address yet
    await post.codes_on()
    assert (await post.account())["email"]["backups"] == 8  # still signed in here
    assert (await post.login(password="wrong"))[0] == 403
    _, got, raw = await post.login()
    assert got["next"] == "code" and got["to"] == "a•••@example.com" and "Set-Cookie" not in raw and "al@example" not in raw
    ticket = got["ticket"]
    assert (await post.ask("/login/code", {}, ticket="x", code=post.code()))[0] == 409
    assert (await post.ask("/login/code", {}, ticket=ticket, code="abc"))[0] == 403
    status, got, raw = await post.ask("/login/code", {}, ticket=ticket, code=f" {post.code()[:3]} {post.code()[3:]} ")
    assert status == 200 and (await post.account(cookie(raw)))["name"] == "Al" and "token" not in got and "known" not in got
    seen = known(raw)
    assert (await post.ask("/login/code", {}, ticket=ticket, code=post.code()))[0] == 409  # once
    count = len(post.sent)
    status, got, again = await post.login(known=seen)  # this browser is known now
    assert "next" not in got and "Set-Cookie" in again and len(post.sent) == count
    assert (await post.login(known="bob_known=made-up"))[1]["next"] == "code"
    await post.ask("/logout", others=True)
    assert (await post.login(known=seen))[1]["next"] == "code"
    # Without "keep me signed in", the browser isn't remembered either.
    _, got, _ = await post.login(remember=False)
    raw = (await post.ask("/login/code", {}, ticket=got["ticket"], code=post.code()))[2]
    assert "bob_known" not in raw and "bob_session" in raw and "Max-Age" not in raw


async def test_codes_cannot_be_guessed_or_kept(post, monkeypatch):
    await post.codes_on()
    _, got, _ = await post.login()
    wrong = "000000" if post.code() != "000000" else "111111"
    for _ in range(5):
        assert (await post.ask("/login/code", {}, ticket=got["ticket"], code=wrong))[0] == 403
    assert (await post.ask("/login/code", {}, ticket=got["ticket"], code=post.code()))[0] == 409
    _, got, _ = await post.login()
    old = post.code()
    assert (await post.ask("/login/again", {}, ticket=got["ticket"]))[0] == 200
    if old != post.code():
        assert (await post.ask("/login/code", {}, ticket=got["ticket"], code=old))[0] == 403
    now = module.time.monotonic()
    with monkeypatch.context() as m:
        m.setattr(module.time, "monotonic", lambda: now + 700)
        assert (await post.ask("/login/code", {}, ticket=got["ticket"], code=post.code()))[0] == 409
    while not (got := (await post.login())[1])["problem"]:
        pass
    assert "a lot of codes" in got["problem"] and len(post.sent) == 1 + 6


async def test_backup_codes(post):
    backups = await post.codes_on()
    assert len(set(backups)) == 8 and backups[0] not in str(post.buddy.store._all("SELECT * FROM settings"))
    post.broken = True
    for _ in range(2):  # the second time it's used up
        _, got, _ = await post.login()
        assert "backup code" in got["problem"]
        status = (await post.ask("/login/code", {}, ticket=got["ticket"], code=backups[0].lower().replace("-", " ")))[0]
    assert status == 403 and (await post.account())["email"]["backups"] == 7
    assert (await post.ask("/login/code", {}, ticket=got["ticket"], code=""))[0] == 403
    fresh = (await post.ask("/account/backups", password=MINE))[1]["backups"]
    assert (await post.ask("/login/code", {}, ticket=got["ticket"], code=backups[1]))[0] == 403
    assert (await post.ask("/login/code", {}, ticket=got["ticket"], code=fresh[1]))[0] == 200


async def test_codes_for_everyone(post):
    _, sam = await add_with(post, "Sam", "sam@example.com")
    assert (await post.ask("/people/codes", on=True))[0] == 409  # the admin would lock themselves out
    await post.confirm()
    assert (await post.ask("/people/codes", on=True))[0] == 200
    assert (await post.ask("/links/mail/delete"))[0] == 409
    assert (await post.ask("/account/codes", sam, on=False, password=PASSWORD))[0] == 409
    _, got, _ = await post.login("sam", PASSWORD)  # the address an admin gave: the code proves it
    assert post.sent[-1][0] == "sam@example.com"
    raw = (await post.ask("/login/code", {}, ticket=got["ticket"], code=post.code()))[2]
    assert (await post.account(cookie(raw)))["email"]["confirmed"]
    post.hub.signin._set_address(2, "", False)
    _, got, _ = await post.login("sam", PASSWORD)
    assert got["next"] == "email"
    assert (await post.ask("/login/again", {}, ticket=got["ticket"]))[0] == 400
    assert (await post.ask("/login/email", {}, ticket=got["ticket"], email="al@example.com"))[0] == 409
    assert (await post.ask("/login/email", {}, ticket=got["ticket"], email="s@example.com"))[1]["next"] == "code"
    assert post.hub.signin.address(2) == ""
    assert (await post.ask("/login/code", {}, ticket=got["ticket"], code=post.code()))[0] == 200
    assert post.hub.signin.confirmed(2) and post.hub.signin.address(2) == "s@example.com"
    post.hub.signin.turn_off()
    assert "next" not in (await post.login("sam", PASSWORD))[1]


async def test_codes_are_for_everyone_once_there_is_email(post):
    post.buddy.store.view(0).set_setting("codes", "")
    assert (await post.login())[1]["next"] == "email"  # even an admin without an address: asked for one, not locked out
    post.hub.mail.on = lambda: False
    assert "next" not in (await post.login())[1]
    post.hub.mail.on = lambda: True
    await post.confirm()
    assert (await post.account())["email"]["everyone"] and (await post.login())[1]["next"] == "code"
    await post.ask("/people/codes", on=False)
    assert "next" not in (await post.login())[1]


async def test_forgot_password(post):
    await add_with(post, "Sam", "sam@example.com")
    await post.confirm()
    count, answers = len(post.sent), []
    for who in ("nobody", "", "sam", "sam@example.com"):  # Sam's isn't confirmed
        status, got, _ = await post.ask("/login/forgot", {}, who=who)
        answers.append((status, sorted(got)))
        assert (await post.ask("/login/reset", {}, ticket=got["ticket"], code="", password="a new password"))[0] == 403
    assert len(post.sent) == count
    _, seen, _ = await post.ask("/login/forgot", {}, who=" AL@example.com ")
    await until(lambda: len(post.sent) > count)
    assert answers == [(200, sorted(seen))] * 4
    assert (await post.ask("/login/code", {}, ticket=seen["ticket"], code=post.code()))[0] == 409  # it isn't for signing in
    assert (await post.ask("/login/reset", {}, ticket=seen["ticket"], code=post.code(), password="short"))[0] == 400
    status, _, raw = await post.ask("/login/reset", {}, ticket=seen["ticket"], code=post.code(), password="a new password")
    assert status == 200 and (await post.account(cookie(raw)))["name"] == "Al"
    assert (await request(post.port, "GET", "/account"))[0] == 401  # signed out everywhere else
    assert (await post.login())[0] == 403 and (await post.login(password="a new password"))[0] == 200
    await until(lambda: "was changed" in post.sent[-1][1].subject)
    for _ in range(4):
        await post.ask("/login/forgot", {}, who="al")
    assert len([1 for _, letter in post.sent if "Forgot" in letter.text]) <= 3


async def test_signing_up(post):
    new = {"name": "Kim", "email": "kim@example.com", "password": PASSWORD}
    page = lambda: request(post.port, "GET", "/", headers={})
    assert 'data-door=""' in (await page())[1] and (await post.ask("/login/new", {}, **new))[0] == 403
    assert (await post.ask("/people/door", on=True))[0] == 200 and 'data-door="open"' in (await page())[1]
    await post.confirm()
    for wrong, status in (({"name": "al"}, 409), ({"name": "<b>"}, 400), ({"email": "kim"}, 400), ({"password": "short"}, 400)):
        assert (await post.ask("/login/new", {}, **{**new, **wrong}))[0] == status
    count = len(post.sent)
    status, taken, _ = await post.ask("/login/new", {}, **{**new, "email": "Al@example.com"})  # doesn't tell a stranger
    assert status == 200 and (await post.ask("/login/join", {}, ticket=taken["ticket"], code=""))[0] == 403 and len(post.sent) == count
    _, got, _ = await post.ask("/login/new", {}, **new)
    await until(lambda: len(post.sent) > count)
    assert sorted(got) == sorted(taken) and post.sent[-1][0] == "kim@example.com" and "Kim" not in post.sent[-1][1].html
    assert len(post.hub.accounts.people()) == 1
    status, _, raw = await post.ask("/login/join", {}, ticket=got["ticket"], code=post.code())
    kim = await post.account(cookie(raw))
    assert (kim["name"], kim["admin"], kim["permissions"], kim["email"]["confirmed"]) == ("Kim", False, [], True)
    assert "Kim just made an account" in post.buddy.store.messages(1)[0]["text"]
    # Switched off again: also for someone halfway.
    _, got, _ = await post.ask("/login/new", {}, **{**new, "name": "Eve", "email": "eve@example.com"})
    await until(lambda: post.sent[-1][0] == "eve@example.com")
    await post.ask("/people/door", on=False)
    assert (await post.ask("/login/join", {}, ticket=got["ticket"], code=post.code()))[0] == 403
    assert len(post.hub.accounts.people()) == 2


async def test_signing_up_cannot_flood_inboxes(post):
    await post.ask("/people/door", on=True)
    got = [(await post.ask("/login/new", {}, name=f"n{n}", email=f"n{n // 4}@example.com", password=PASSWORD))[0] for n in range(20)]
    assert got[:4] == [200, 200, 200, 429] and got.count(200) == 10


def test_letters_are_safe_and_readable():
    made = letters.sign_in("boB", "<b>Al</b>", "012345", 10)
    assert "<b>Al" not in made.html and "012345" in made.html and "012 345" in made.text and "012345" not in made.subject
