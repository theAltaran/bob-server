""""Good morning": the weather, today's reminders and what's new in the library, put together by code, so none of it is made up."""

import re
import time
from datetime import datetime

from buddy.seerr import Seerr, SeerrError, listed
from buddy.store import Store
from buddy.weather import Weather, WeatherError
from buddy.when import say_when

_HELLO = r"(?:(?:hey|hi|hello|ok|okay|oh|well|yo)\W+)*"
_HIM = r"(?:\W+(?:bob|buddy|to you|to you too|sir|my friend))*"
#: Only when that's all they say: "good morning, turn on the lights" is about the lights.
_ASKED = re.compile(
    rf"\W*{_HELLO}(?:bob\W+)?(?:(?:a )?(?:very )?good ?morning|top of the morning|mornin['’g]?){_HIM}"
    r"(?:\W+(?:what['’]?s (?:up|new|happening|going on)|how['’]?s (?:my|the) day(?: looking| look)?|what['’]?s (?:on|in store)|brief me|catch me up)(?: (?:for )?(?:me )?today)?)?\W*"
    rf"|\W*{_HELLO}(?:bob\W+)?(?:(?:please|can you|could you)\W+)*(?:(?:give|tell|read)(?: me)? |what['’]?s |start |i want |let['’]?s hear )?(?:my |the |a )?(?:morning|daily) (?:briefing|brief|report|update)(?: please)?\W*"
    rf"|\W*{_HELLO}(?:bob\W+)?brief me(?: please)?\W*", re.I)
_DAY, _MOST_BACK, _TITLES = 86400, 7 * 86400, 4


def wanted(text: str) -> bool:
    return bool(_ASKED.fullmatch(text))


def briefing(store: Store, now: datetime, weather: Weather | None, seerr: Seerr | None) -> str:
    said = [_hello(store, now)]
    if weather is not None and weather.on(store):
        try:
            said.append(weather.brief(store))
        except WeatherError:
            said.append("I couldn't get the weather just now.")
    today = [r for r in store.reminders() if datetime.fromtimestamp(r["due"], now.tzinfo).date() <= now.date()]
    if today:
        told = [f"{'a timer' if r['text'] == 'timer' else r['text']} {say_when(datetime.fromtimestamp(r['due'], now.tzinfo), now)}" for r in today]
        said.append(f"You have {len(today)} reminder{'s' if len(today) > 1 else ''} today: {'; '.join(told)}.")
    else:
        said.append("No reminders today.")
    if seerr is not None and seerr.on():
        last = store.setting("briefed")
        since = max(time.time() - _MOST_BACK, min(time.time() - _DAY, int(last) if last.isdigit() else time.time()))
        try:
            titles, more = seerr.added(since, _TITLES)
            said.append(f"New in {seerr.library()}: {listed([*titles, *([f'{more} more'] if more else [])])}." if titles else f"Nothing new in {seerr.library()}.")
            store.set_setting("briefed", str(int(time.time())))
        except SeerrError:
            said.append(f"I couldn't check what's new in {seerr.library()}.")
    return " ".join(said)


def _hello(store: Store, now: datetime) -> str:
    name = next((m[1] for f in store.facts() if (m := re.match(r"the user's name is ([\w'’-]+)", f["text"], re.I))), "")
    return f"Good {'morning' if now.hour < 12 else 'afternoon' if now.hour < 18 else 'evening'}{', ' + name if name else ''}! It's {now:%A}."
