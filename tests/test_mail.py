import smtplib

import pytest
from test_accounts import body
from test_app import request, site  # noqa: F401

from buddy import mail as module

PASSWORD = "app password 123"
GOOD = {"host": "smtp.example.com", "port": "465", "user": "al@example.com", "password": PASSWORD, "sender": "al@example.com"}


class Server:
    """A mail server, pretending."""
    log, refuse, secure = [], None, True

    def __init__(self, host, port, **options):
        if host != "smtp.example.com":
            raise OSError("no such host")
        self.log.append((type(self).__name__, port))

    def starttls(self, context):
        if not self.secure:
            raise smtplib.SMTPNotSupportedError("no")
        self.log.append("tls")

    def login(self, user, password):
        self.log.append("login")
        if password != PASSWORD:
            raise smtplib.SMTPAuthenticationError(535, b"al@example.com is wrong")

    def send_message(self, message):
        if self.refuse:
            raise self.refuse
        self.log.append(message)

    def close(self):
        pass


class ServerSSL(Server):
    pass


@pytest.fixture
async def mail(site, monkeypatch):
    monkeypatch.setattr(module.smtplib, "SMTP", Server)
    monkeypatch.setattr(module.smtplib, "SMTP_SSL", ServerSSL)
    monkeypatch.setattr(Server, "log", [])
    _, port = site
    return lambda path="", **data: request(port, "POST", "/links/mail" + path, data), lambda: request(port, "GET", "/account")


async def test_settings(mail, site, caplog):  # noqa: F811
    post, account = mail
    codes_off = lambda: request(site[1], "POST", "/people/codes", {"on": False})
    for wrong, tell in (({"host": "http://x"}, "mail server"), ({"port": "smtp"}, "port is a number"), ({"sender": "al"}, "email address"), ({"password": ""}, "Type the password"),
                        ({"password": "nope"}, "app password"), ({"host": "elsewhere.com"}, "couldn't reach")):
        status, raw = await post(**{**GOOD, **wrong})
        assert status == 400 and tell in raw, wrong
    assert body((await account())[1])["links"]["mail"]["password"] is False
    assert "isn't set up" in (await post("/test", to="al@example.com"))[1]
    assert (await post(**GOOD))[0] == 200
    raw = (await account())[1]
    assert PASSWORD not in raw and body(raw)["links"]["mail"] == {"host": "smtp.example.com", "port": 465, "user": "al@example.com", "sender": "al@example.com", "password": True, "test_to": ""}
    assert (await post(**{**GOOD, "password": "", "sender": "bob@example.com"}))[0] == 200  # the saved one, for the same server
    assert "Type the password" in (await post(**{**GOOD, "password": "", "host": "other.example.com"}))[1]
    assert (await post("/delete"))[0] == 409  # sign-in codes need it
    assert (await codes_off())[0] == 200
    assert (await post("/delete"))[0] == 200
    assert body((await account())[1])["links"]["mail"]["host"] == ""
    assert PASSWORD not in caplog.text and "al@example.com" not in caplog.text


async def test_always_encrypted(mail, monkeypatch):
    post, _ = mail
    assert (await post(**{**GOOD, "port": "587"}))[0] == 200 and Server.log == [("Server", 587), "tls", "login"]
    monkeypatch.setattr(Server, "secure", False)
    Server.log.clear()
    assert "secure connection" in (await post(**{**GOOD, "port": "25"}))[1] and "login" not in Server.log


async def test_sending(mail, monkeypatch):
    post, account = mail
    await post(**GOOD)
    assert (await post("/test", to="sam@example.com"))[0] == 200
    assert body((await account())[1])["links"]["mail"]["test_to"] == "sam@example.com"
    sent = Server.log[-1]
    assert sent["To"] == "sam@example.com" and "<al@example.com>" in sent["From"] and "can send email" in sent.get_body(("plain",)).get_content()
    html = sent.get_body(("html",))
    assert "cid:face" in html.get_content() and "<script" not in html.get_content()
    assert [p["Content-ID"] for p in sent.walk() if p.get_content_type() == "image/png"] == ["<face>"]
    for to in ("sam", "sam@example.com\r\nBcc: x@example.com", "a@example.com, b@example.com"):
        assert (await post("/test", to=to))[0] == 400
    assert body((await account())[1])["links"]["mail"]["test_to"] == "sam@example.com"  # only what worked
    monkeypatch.setattr(Server, "refuse", smtplib.SMTPSenderRefused(553, b"no", "al@example.com"))
    assert "belong to the account" in (await post("/test", to="sam@example.com"))[1]
