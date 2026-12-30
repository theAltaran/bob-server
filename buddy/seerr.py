"""Movies and shows, through Seerr (or Overseerr, or Jellyseerr). An admin connects it once, for everyone.

boB signs in there as a user of his own, so Seerr's admin decides what he may do, and whether his requests wait for approval.
"""

import json
import logging
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime

from buddy.accounts import Refused
from buddy.home import tidy_address
from buddy.mind import _open
from buddy.store import Store

log = logging.getLogger("buddy.seerr")

_UNKNOWN, _PENDING, _COMING, _PARTLY, _HERE, _BLOCKED, _DELETED = range(1, 8)  # Seerr's numbers for how a title stands
_DECLINED, _COMPLETED = 3, 5  # and for a request
_ADMIN, _MANAGES, _MAY, _MAY_MOVIE, _MAY_SHOW, _APPROVED, _APPROVED_MOVIE, _APPROVED_SHOW = 2, 16, 32, 262144, 524288, 128, 256, 512  # what a user may do
_WAITING = """CREATE TABLE IF NOT EXISTS awaited (user INTEGER NOT NULL, kind TEXT NOT NULL, item INTEGER NOT NULL, season INTEGER NOT NULL DEFAULT 0,
  title TEXT NOT NULL, at INTEGER NOT NULL, partly INTEGER NOT NULL DEFAULT 0, told INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (user, kind, item, season))"""
_PATIENCE = 6 * 3600  # a season that has some episodes for this long is still coming out, not still downloading
_FORGET = 365 * 86400
_MOST = 5_000_000  # bytes. Someone with a long career has a long list


class SeerrError(Exception):
    """The message is what to say about it."""


def plain(text: str) -> str:
    """For comparing titles and names: "Amélie!" and "amelie" are the same."""
    text = unicodedata.normalize("NFKD", text.lower().replace("&", " and "))
    text = "".join(c for c in text if not unicodedata.combining(c)).replace("'", "").replace("’", "")
    return re.sub(r"^(?:the|a|an) (?=.)", "", " ".join(re.sub(r"[^\w]+", " ", text).split()))


def _fetch(url: str, cookie: str, data: dict | None = None, timeout: float = 15) -> tuple[int, object, str]:
    """The status, the answer, and the cookie of a new session if there is one."""
    request = urllib.request.Request(url, None if data is None else json.dumps(data).encode(), {"Content-Type": "application/json", **({"Cookie": cookie} if cookie else {})})
    with _open(request, timeout=timeout) as response:
        new = [c.partition(";")[0] for c in response.headers.get_all("Set-Cookie", [])]
        return response.status, json.loads(response.read(_MOST)), "; ".join(new)


def _why(exc: urllib.error.HTTPError) -> dict:
    with exc:
        try:
            got = json.loads(exc.read(20000))
            return got if isinstance(got, dict) else {}
        except (OSError, ValueError):
            return {}


class Seerr:
    def __init__(self, store: Store) -> None:
        self._shared = store.view(0)  # it's for everyone
        store._write(_WAITING)
        self._lock = threading.Lock()
        self._session = ""  # only kept in memory

    def _saved(self) -> dict:
        return json.loads(self._shared.setting("seerr") or "{}")

    def on(self) -> bool:
        return bool(self._saved())

    def library(self) -> str:
        """What people here call the place the movies end up in."""
        return self._saved().get("library") or "Jellyfin"

    def about(self) -> dict:
        """What an admin's Settings may show. Not the password."""
        got = self._saved()
        return {"url": got.get("url", ""), "email": got.get("email", ""), "name": got.get("name", ""), "waits": got.get("waits") or [], "library": got.get("library", ""), "password": bool(got)}

    @staticmethod
    def _sign_in(at: dict) -> tuple[dict, str]:
        _, user, cookie = _fetch(at["url"] + "/api/v1/auth/local", "", {"email": at["email"], "password": at["password"]}, 10)
        if not cookie:
            raise ValueError("no session")
        return _fetch(at["url"] + "/api/v1/auth/me", cookie, None, 10)[1], cookie

    def save(self, address: str, email: str, password: str, library: str = "") -> None:
        """Changes nothing unless it works. Slow, so run it beside the event loop."""
        url, email, old = tidy_address(address, 5055), email.strip(), self._saved()
        if url is None:
            raise Refused(400, "That doesn't look like an address. Try something like http://192.168.1.20:5055")
        if not re.fullmatch(r"[^\s@]{1,100}@[^\s@]{1,150}", email):
            raise Refused(400, "Use the email address of that Seerr user, not the name. Seerr shows it under Users.")
        if not password:
            if (old.get("url"), old.get("email")) != (url, email):  # a saved password is never sent anywhere else
                raise Refused(400, "Type the password too.")
            password = old["password"]
        library = " ".join(library.split())
        if len(library) > 40 or not re.fullmatch(r"[\w .,&'’!+-]*", library):
            raise Refused(400, "Keep that name under 40 letters, without unusual signs.")
        if len(password) > 500:
            raise Refused(400, "That password is too long.")
        try:
            if "version" not in _fetch(url + "/api/v1/status", "", timeout=8)[1]:  # is it Seerr at all? Then it may have the password
                raise ValueError
        except urllib.error.HTTPError as exc:
            with exc:
                raise Refused(400, "That address sends visitors on to another one. Use the address your browser ends up at. Nothing was changed."
                              if 300 <= exc.code < 400 else "Something answered at that address, but it isn't Seerr. Nothing was changed.") from exc
        except (ValueError, TypeError) as exc:
            raise Refused(400, "Something answered at that address, but it isn't Seerr. Nothing was changed.") from exc
        except OSError as exc:
            here = re.search(r"//(localhost|127\.|\[::1)", url)
            raise Refused(400, "I couldn't reach Seerr at that address." + (" boB runs in his own container, so use the server's own address, not localhost." if here else "")
                          + " Nothing was changed.") from exc
        new = {"url": url, "email": email, "password": password}
        try:
            user, cookie = self._sign_in(new)
            may = int(user["permissions"])
            name = str(user.get("displayName") or email)[:60]
        except urllib.error.HTTPError as exc:
            why = str(_why(exc))
            log.warning("Seerr answered %d to signing in", exc.code)
            raise Refused(400, ("Seerr's CSRF protection keeps boB out. It's in Seerr under Settings, Network." if "csrf" in why.lower() else
                                "Password sign-in is switched off in Seerr. It's under Settings, Users." if "disabled" in why else
                                "Seerr didn't accept that email and password. It has to be a Seerr password, not one from Jellyfin." if exc.code in (401, 403) else
                                "Seerr had a problem.") + " Nothing was changed.") from exc
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise Refused(400, "Signing in to Seerr didn't work. Try again in a minute. Nothing was changed.") from exc
        if not may & (_ADMIN | _MAY | _MAY_MOVIE | _MAY_SHOW):
            raise Refused(400, f"That works, but {name} isn't allowed to request anything. Tick Request for them in Seerr, under Users. Nothing was changed.")
        always = may & (_ADMIN | _MANAGES | _APPROVED)
        waits = [what for what, bit in (("movies", _APPROVED_MOVIE), ("shows", _APPROVED_SHOW)) if not always and not may & bit]  # for approval
        with self._lock:
            self._session = cookie
            self._shared.set_setting("seerr", json.dumps({**new, "name": name, "waits": waits, "library": library}))

    def forget(self) -> None:
        with self._lock:
            self._session = ""
            self._shared.set_setting("seerr", "")

    # --- looking and asking ---

    def _call(self, path: str, data: dict | None = None):
        saved = self._saved()
        if not saved:
            raise SeerrError("I'm not connected to a movie server anymore.")
        try:
            for fresh in (False, True):
                with self._lock:
                    if fresh and self._session == used or not self._session:
                        self._session = self._sign_in(saved)[1]
                    used = self._session
                try:
                    return _fetch(saved["url"] + "/api/v1" + path, used, data)[:2]
                except urllib.error.HTTPError as exc:
                    why = _why(exc)
                    if fresh or exc.code not in (401, 403) or "message" in why:
                        raise self._refused(exc.code, path, str(why.get("message", "")), data is not None) from exc
                    # Seerr doesn't know this session anymore, so it did nothing: sign in and ask again
        except urllib.error.HTTPError as exc:
            _why(exc)
            log.warning("Seerr answered %d to signing in", exc.code)
            raise SeerrError("Seerr doesn't let me sign in anymore. An admin can fix that in Settings, under Connections." if exc.code in (401, 403) else
                             "Seerr had a problem with that. Try again in a minute.") from exc
        except (OSError, ValueError) as exc:
            log.warning("Seerr: %s", type(exc).__name__)
            raise SeerrError("I didn't get an answer from Seerr." + (" Check whether it was requested before trying again." if data else " Try again in a minute.")) from exc

    @staticmethod
    def _refused(code: int, path: str, why: str, asking: bool) -> SeerrError:
        log.warning("Seerr answered %d to %s: %s", code, path.split("?")[0], why[:200])
        if asking and code == 409:
            return SeerrError("That one's already been requested.")
        if asking and code == 403:
            return SeerrError("Seerr says that's too many requests for now." if "uota" in why else "That one is on Seerr's blocklist, so I can't request it." if "blocklist" in why
                              else "I'm not allowed to request that. An admin can change that in Seerr, under Users.")
        return SeerrError("Seerr had a problem with that. Try again in a minute.")

    def _search(self, query: str) -> list[dict]:
        return self._call("/search?page=1&language=en&query=" + urllib.parse.quote(query, safe=""))[1]["results"]

    def find(self, kind: str = "", title: str = "", year: int = 0, actor: str = "", skip: set = frozenset()) -> list[dict]:
        """What it could be, best first: one if it's clear, up to three to pick from, or none. `kind`: movie, tv or ""."""
        try:
            return self._find(kind, title, year, actor, skip)
        except (KeyError, TypeError, ValueError, AttributeError, IndexError) as exc:
            log.exception("could not read Seerr's answer")
            raise SeerrError("Seerr sent something I can't read.") from exc

    def _find(self, kind, title, year, actor, skip) -> list[dict]:
        def fits(found: list[dict]) -> list[dict]:
            rows = [_row(r) for r in found if r.get("mediaType") in ("movie", "tv") and not r.get("adult")]
            rows = list({(r["kind"], r["id"]): r for r in reversed(rows)}.values())[::-1]
            rows = [r for r in rows if (r["kind"], r["id"]) not in skip]
            rows = [r for r in rows if not year or r["year"] and abs(r["year"] - year) <= 1]
            return [r for r in rows if r["kind"] == kind] or rows  # people call a series a movie, and the other way around

        if title:
            rows = fits(self._search(title)) or (fits(self._search(f"{title} year:{year}")) if year else [])
        else:
            people = [r for r in self._search(actor) if r.get("mediaType") == "person"] if actor else []
            rows = fits(self._call(f"/person/{int(people[0]['id'])}/combined_credits?language=en")[1]["cast"]) if people else []
            rows.sort(key=lambda r: -r["votes"])
        named = lambda some: [r for r in some if plain(r["title"]) == plain(title)]
        exact = named(rows)
        if actor and title:
            looked = self._details([*exact, *(r for r in rows if r not in exact)][:8])
            return [r for r in looked if any(_same_person(actor, name) for name in r["cast"])][:3]
        # Plenty of things share a name. Leave out the ones hardly anyone has seen, unless they're new.
        most = max((r["votes"] for r in rows), default=0)
        known = [r for r in rows if r["votes"] >= most * .02 or r["year"] >= date.today().year]
        if exact and not named(known):
            return self._details([*known[:2], exact[0]])  # it has that very name, but they may well mean a known one
        return self._details((named(known) or known)[:3])

    def _details(self, rows: list[dict]) -> list[dict]:
        """The same with who's in it, and what's already here."""
        if not rows:
            return []
        with ThreadPoolExecutor(4) as pool:
            return [_full(row, got[1]) for row, got in zip(rows, pool.map(lambda r: self._call(f"/{r['kind']}/{r['id']}?language=en"), rows))]

    def request(self, item: dict, seasons: list[int] = (), who: int = 0) -> bool:
        """Ask for it. Returns whether it still waits for someone's approval."""
        status, got = self._call("/request", {"mediaType": item["kind"], "mediaId": item["id"], **({"seasons": list(seasons)} if item["kind"] == "tv" else {})})
        if status != 201:  # it answers 202 when there was nothing left to ask for
            raise SeerrError("That one's already been requested.")
        self.await_it(item, seasons, who)
        log.info("requested for person %d: %s%s", who, item["title"], f", seasons {list(seasons)}" if seasons else "")
        return isinstance(got, dict) and got.get("status") == _PENDING - 1

    # --- telling whoever asked ---

    def await_it(self, item: dict, seasons: list[int], who: int) -> None:
        """Remember that `who` wants to hear when this is there. A season at a time: they arrive like that."""
        for season in seasons or [0]:
            self._shared._write("INSERT OR REPLACE INTO awaited (user, kind, item, season, title, at) VALUES (?, ?, ?, ?, ?, ?)",
                                who, item["kind"], item["id"], season, item["title"], int(time.time()))

    def arrived(self) -> list[tuple[int, str]]:
        """What to tell whom now. Each thing is only told once. Slow, so run it beside the event loop."""
        now, out = int(time.time()), []
        self._shared._write("DELETE FROM awaited WHERE at < ?", now - _FORGET)
        rows = self._shared._all("SELECT * FROM awaited ORDER BY user, at, season") if self.on() else []
        looked: dict[tuple, dict] = {}
        for kind, item in dict.fromkeys((r["kind"], r["item"]) for r in rows):  # all of it first, so nothing is crossed off and then not told
            try:
                looked[kind, item] = _standing(self._call(f"/{kind}/{item}?language=en")[1])
            except SeerrError:
                if not looked:
                    break  # it's off, most likely. Next time, then
            except (KeyError, TypeError, AttributeError) as exc:
                log.warning("could not read how %s %d stands: %s", kind, item, type(exc).__name__)
        for user, kind, item in dict.fromkeys((r["user"], r["kind"], r["item"]) for r in rows if (r["kind"], r["item"]) in looked):
            standing, news = looked[kind, item], {"here": [], "partly": [], "declined": []}
            mine = [r for r in rows if (r["user"], r["kind"], r["item"]) == (user, kind, item)]
            for r in mine:
                state, key = standing.get(r["season"], ""), (user, kind, item, r["season"])
                if state in ("here", "declined"):
                    self._shared._write("DELETE FROM awaited WHERE user = ? AND kind = ? AND item = ? AND season = ?", *key)
                    news[state].append(r["season"])
                elif state == "partly" and not r["partly"]:
                    self._shared._write("UPDATE awaited SET partly = ? WHERE user = ? AND kind = ? AND item = ? AND season = ?", now, *key)
                elif state == "partly" and not r["told"] and now - r["partly"] > _PATIENCE:
                    self._shared._write("UPDATE awaited SET told = 1 WHERE user = ? AND kind = ? AND item = ? AND season = ?", *key)
                    news[state].append(r["season"])
            title, name = mine[0]["title"], self.library()
            part = lambda seasons: f"{'Season' if len(seasons) == 1 else 'Seasons'} {listed(seasons)} of {title}" if seasons[0] else title
            if news["here"]:
                out.append((user, f"Good news! {part(news['here'])} {'are' if len(news['here']) > 1 else 'is'} ready to watch in {name}."))
            if news["partly"]:
                out.append((user, f"The first episodes of {part(news['partly'])[0].lower() + part(news['partly'])[1:]} are in {name}. The rest will follow."))
            if news["declined"]:
                out.append((user, f"{part(news['declined'])} won't be coming: the request was turned down in Seerr."))
        return out

    def added(self, since: float, most: int) -> tuple[list[str], int]:
        """What's new in the library, newest first: up to `most` titles, and how many more there are."""
        try:
            got = self._call("/media?filter=allavailable&sort=mediaAdded&take=40")[1]["results"]
            new = [m for m in got if m.get("mediaType") in ("movie", "tv") and datetime.fromisoformat(m["mediaAddedAt"]).timestamp() > since]
            with ThreadPoolExecutor(4) as pool:
                shown = list(pool.map(lambda m: self._call(f"/{m['mediaType']}/{int(m['tmdbId'])}?language=en")[1], new[:most]))
            return [str(g.get("title") or g.get("name") or "something without a name")[:100] for g in shown], len(new) - len(shown)
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            log.warning("could not read what's new: %s", type(exc).__name__)
            raise SeerrError("Seerr sent something I can't read.") from exc


def listed(things: list) -> str:
    """"1, 2 and 3"."""
    names = [str(t) for t in things]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _standing(got: dict) -> dict[int, str]:
    """By season, or 0 for a movie: "here", "partly", "declined", or nothing yet."""
    media = got.get("mediaInfo") or {}
    asked = [r for r in media.get("requests") or [] if not r.get("is4k")]
    tv = "seasons" in got
    have = {s["seasonNumber"]: s.get("status") for s in media.get("seasons") or []} if tv else {0: media.get("status")}
    wanted = lambda states: {s["seasonNumber"] for r in asked if (r.get("status") == _DECLINED) is states for s in (r.get("seasons") or [] if tv else [{"seasonNumber": 0}])}
    out = {n: {_HERE: "here", _PARTLY: "partly"}.get(status, "") for n, status in have.items()}
    out |= {n: "declined" for n in wanted(True) - wanted(False) if not out.get(n) and have.get(n) not in (_PENDING, _COMING)}
    return out


def _row(r: dict) -> dict:
    when = str(r.get("releaseDate") or r.get("firstAirDate") or "")
    return {"kind": r["mediaType"], "id": int(r["id"]), "title": str(r.get("title") or r.get("name") or "")[:150],
            "year": int(when[:4]) if re.match(r"\d{4}", when, re.ASCII) else 0, "votes": r.get("voteCount") or 0}


def _full(row: dict, got: dict) -> dict:
    media = got.get("mediaInfo") or {}
    status = media.get("status") or _UNKNOWN
    cast = [str(c["name"]) for c in (got.get("credits") or {}).get("cast", [])]
    seasons = [s["seasonNumber"] for s in got.get("seasons") or [] if s["seasonNumber"] > 0 and s.get("episodeCount")]
    taken = {s["seasonNumber"] for s in media.get("seasons") or [] if s.get("status") not in (None, _UNKNOWN, _DELETED)}
    taken |= {s["seasonNumber"] for r in media.get("requests") or [] if not r.get("is4k") and r.get("status") not in (_DECLINED, _COMPLETED) for s in r.get("seasons") or []}
    state = {_PENDING: "asked", _COMING: "asked", _HERE: "here", _BLOCKED: "blocked"}.get(status, "")
    missing = [s for s in seasons if s not in taken]
    if row["kind"] == "tv" and missing and state in ("asked", "here"):
        state = ""  # a new season came out since
    return {**row, "cast": cast, "state": state, "seasons": seasons, "missing": missing}


def _same_person(said: str, name: str) -> bool:
    """Everything they said of the name is in it: "Pratt" or "Chris Pratt" for "Chris Pratt"."""
    wanted = set(plain(said).split())
    return bool(wanted) and wanted <= set(plain(name).split())
