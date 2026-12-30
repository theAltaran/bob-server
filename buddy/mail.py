"""Sending email through someone's own mail server. Set up by an admin. letters.py has what it looks like."""

import json
import logging
import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

from buddy import letters
from buddy.accounts import Refused
from buddy.store import Store

log = logging.getLogger("buddy.mail")

ADDRESS = re.compile(r"[\w.+'-]{1,64}@(?:[a-z0-9-]+\.)+[a-z0-9-]{2,}", re.I | re.ASCII)
_TIMEOUT = 15


class MailError(Exception):
    """The message is what to say about it."""


class Mail:
    def __init__(self, store: Store, name: str = "boB") -> None:
        self._shared, self._name = store.view(0), name

    def _saved(self) -> dict:
        return json.loads(self._shared.setting("mail") or "{}")

    def on(self) -> bool:
        return bool(self._saved())

    def about(self) -> dict:
        """What an admin's Settings may show. Not the password."""
        got = self._saved()
        return {"host": got.get("host", ""), "port": got.get("port", 465), "user": got.get("user", ""), "sender": got.get("sender", ""), "password": bool(got),
                "test_to": self._shared.setting("mail_test")}

    # These wait for the mail server, so run them beside the event loop.

    def save(self, host: str, port: str, user: str, password: str, sender: str) -> None:
        """Changes nothing unless signing in works."""
        host, user, sender, old = host.strip().lower(), user.strip(), sender.strip(), self._saved()
        if not re.fullmatch(r"[a-z0-9.-]{1,253}", host, re.ASCII):
            raise Refused(400, "That doesn't look like a mail server. Try something like smtp.zoho.com")
        if not (port.isascii() and port.isdigit() and 0 < int(port) < 65536):
            raise Refused(400, "The port is a number, usually 465 or 587.")
        if not ADDRESS.fullmatch(sender):
            raise Refused(400, "That doesn't look like an email address to send from.")
        if not password:
            if (old.get("host"), old.get("user")) != (host, user):  # a saved password is never sent to another server
                raise Refused(400, "Type the password too.")
            password = old["password"]
        if not re.fullmatch(r"[\x20-\x7e]{1,200}", user) or not re.fullmatch(r"[\x20-\x7e]{1,500}", password):
            raise Refused(400, "I can't use that username or password. Only plain letters, numbers and signs work.")
        new = {"host": host, "port": int(port), "user": user, "password": password, "sender": sender}
        try:
            self._connect(new).close()
        except MailError as exc:
            raise Refused(400, f"{exc} Nothing was changed.") from exc
        self._shared.set_setting("mail", json.dumps(new))

    def forget(self) -> None:
        self._shared.set_setting("mail", "")
        self._shared.set_setting("mail_test", "")

    @staticmethod
    def _connect(to: dict) -> smtplib.SMTP:
        """Signed in, and always encrypted: from the start on port 465, and before anything is said on the others."""
        server, secure = None, ssl.create_default_context()
        try:
            if to["port"] == 465:
                server = smtplib.SMTP_SSL(to["host"], 465, local_hostname="[127.0.0.1]", timeout=_TIMEOUT, context=secure)
            else:
                server = smtplib.SMTP(to["host"], to["port"], local_hostname="[127.0.0.1]", timeout=_TIMEOUT)
                server.starttls(context=secure)
            server.login(to["user"], to["password"])
            return server
        except (smtplib.SMTPException, OSError) as exc:
            if server:
                server.close()
            log.warning("mail: %s %s", type(exc).__name__, getattr(exc, "smtp_code", ""))  # not its message: that can hold the address
            if isinstance(exc, smtplib.SMTPAuthenticationError):
                tell = "The mail server didn't accept that username and password. If you sign in with a code from your phone, it needs an app password instead."
            elif isinstance(exc, ssl.SSLCertVerificationError):
                tell = "The mail server's certificate isn't right for that name, so I didn't sign in."
            elif isinstance(exc, (smtplib.SMTPNotSupportedError, ssl.SSLError)):
                tell = "I couldn't make a secure connection on that port. Try 465 or 587."
            elif isinstance(exc, smtplib.SMTPException):
                tell = "The mail server had a problem. Check the server and port."
            else:
                tell = "I couldn't reach that mail server. Check the server and port."
            raise MailError(tell) from exc

    def send(self, to: str, letter: letters.Letter) -> None:
        saved = self._saved()
        if not saved:
            raise MailError("Email isn't set up yet.")
        if not ADDRESS.fullmatch(to.strip()):
            raise MailError("That doesn't look like an email address.")
        message = EmailMessage()
        message["From"], message["To"], message["Subject"] = formataddr((self._name, saved["sender"])), to.strip(), " ".join(letter.subject.split())
        message["Date"], message["Message-ID"] = formatdate(), make_msgid(domain=saved["sender"].rpartition("@")[2])
        message.set_content(letter.text)
        message.add_alternative(letter.html, subtype="html")
        message.get_payload()[1].add_related(letters.FACE.read_bytes(), "image", "png", cid="<face>", disposition="inline", filename="face.png")
        server = self._connect(saved)
        try:
            server.send_message(message)
        except smtplib.SMTPRecipientsRefused as exc:
            raise MailError("The mail server won't send to that address.") from exc
        except (smtplib.SMTPException, OSError) as exc:
            log.warning("mail: %s %s", type(exc).__name__, getattr(exc, "smtp_code", ""))
            raise MailError("The mail server didn't take the message. The “from” address usually has to belong to the account you sign in with.") from exc
        finally:
            server.close()

    def test(self, to: str) -> None:
        try:
            self.send(to, letters.test(self._name))
        except MailError as exc:
            raise Refused(400, str(exc)) from exc
        self._shared.set_setting("mail_test", to.strip())  # to fill it in next time
