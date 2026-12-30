"""The weather, from Pirate Weather. An admin's key serves everyone; each person has their own zip code and can switch it off.

The model never looks anything up itself: it's handed a short report, and answers from that.
"""

import json
import logging
import re
import threading
import time
import urllib.error
from datetime import datetime
from zoneinfo import ZoneInfo

from buddy.accounts import Refused
from buddy.mind import _fetch
from buddy.store import Store

log = logging.getLogger("buddy.weather")

_FORECAST = "https://api.pirateweather.net/forecast/{key}/{lat},{lon}?units=us"
_ZIP = "https://api.zippopotam.us/us/{zip}"  # where a zip code is
_FRESH = 600  # seconds. A key gets a fixed number of requests a month

_WEATHER = re.compile(
    r"\b(weather|forecast|umbrella|rain\s?coat|(rain|snow|storm|thunder)(s|y|ing|storms?|fall)?|sleet|hail|drizzl\w+|tornado(es)?|hurricanes?|blizzard|wind\s?chill"
    r"|humid|windy|sunny|cloudy|overcast|foggy|sunrise|sunset)\b"
    r"|\b(temp(erature)?s?|humidity|hot|cold|warm|chilly|cool|freezing|degrees|nice)\b.*\b(outside|outdoors|out|today|tonight|tomorrow|week(end)?|\w+day)\b", re.I)
_INDOORS = re.compile(r"\b(in|of) (the|my|our) (?!morning|afternoon|evening|next|city|area|forecast|rain|snow)|\binside\b", re.I)


def about_weather(text: str) -> bool:
    """Whether this is about the weather outside, not the temperature in a room."""
    return bool(_WEATHER.search(text) and not _INDOORS.search(text))


class WeatherError(Exception):
    """The message is what to say about it."""


class Weather:
    def __init__(self, store: Store) -> None:
        self._shared = store.view(0)  # the key is for everyone
        self._lock = threading.Lock()
        self._reports: dict[tuple, tuple[float, dict]] = {}

    @staticmethod
    def _place(store: Store) -> dict:
        return json.loads(store.setting("weather") or "{}")

    def on(self, store: Store) -> bool:
        return bool(self._place(store).get("on") and self._shared.setting("weather_key"))

    def about(self, store: Store) -> dict:
        """What Settings may show. Not the key."""
        got = self._place(store)
        return {"on": bool(got.get("on")), "zip": got.get("zip", ""), "place": got.get("place", ""), "key": bool(self._shared.setting("weather_key"))}

    # These wait for other servers, so run them beside the event loop.

    def save(self, store: Store, zip_code: str, on: bool, key: str) -> None:
        """Someone's zip code, and a new key if there is one. Changes nothing unless it all works."""
        zip_code, key, old = zip_code.strip(), key.strip(), self._place(store)
        if not re.fullmatch(r"\d{5}", zip_code, re.ASCII):
            raise Refused(400, "Type a US zip code, five digits.")
        if key and not re.fullmatch(r"[\w-]{8,200}", key, re.ASCII):
            raise Refused(400, "That doesn't look like a key. Copy the whole thing, with no spaces.")
        if on and not key and not self._shared.setting("weather_key"):
            raise Refused(400, "The weather needs a Pirate Weather key first. An admin can add one here.")
        place = old if old.get("zip") == zip_code else self._find(zip_code)
        if key:
            try:
                self._get(key, place)
            except WeatherError as exc:
                raise Refused(400, f"{exc} Nothing was changed.") from exc
            self._shared.set_setting("weather_key", key)
        store.set_setting("weather", json.dumps({**place, "on": on}))

    def forget_key(self) -> None:
        self._shared.set_setting("weather_key", "")
        with self._lock:
            self._reports.clear()

    @staticmethod
    def _find(zip_code: str) -> dict:
        try:
            got = _fetch(_ZIP.format(zip=zip_code), None, "", 10)["places"][0]
            # Two decimals is about a kilometer: finer than the forecast, and no more than it needs to know.
            return {"zip": zip_code, "place": f"{got['place name']}, {got['state abbreviation']}"[:80],
                    "lat": round(float(got["latitude"]), 2), "lon": round(float(got["longitude"]), 2)}
        except urllib.error.HTTPError as exc:
            with exc:
                raise Refused(400, "I can't find that zip code." if exc.code == 404 else "I couldn't look up that zip code. Try again in a minute.") from exc
        except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
            raise Refused(400, "I couldn't look up that zip code. Try again in a minute.") from exc

    def _get(self, key: str, place: dict) -> dict:
        where = place["lat"], place["lon"]
        try:
            got = _fetch(_FORECAST.format(key=key, lat=where[0], lon=where[1]), None, "", 12)
            got["currently"]["temperature"], got["daily"]["data"][0], ZoneInfo(got["timezone"])
        except urllib.error.HTTPError as exc:
            with exc:
                log.warning("Pirate Weather answered %d", exc.code)  # never the address: the key is in it
                raise WeatherError("Pirate Weather doesn't accept that key. A new one can take 20 minutes to start working." if exc.code in (401, 403) else
                                   "The weather key has used up its requests for this month." if exc.code == 429 else
                                   "Pirate Weather is having trouble. Try again in a minute.") from exc
        except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
            log.warning("could not get the weather: %s", type(exc).__name__)
            raise WeatherError("I can't reach Pirate Weather right now. Try again in a minute.") from exc
        with self._lock:
            self._reports = {k: v for k, v in self._reports.items() if time.monotonic() - v[0] < _FRESH}
            self._reports[where] = time.monotonic(), got
        return got

    def report(self, store: Store) -> str:
        """The weather where this person is, in words. Raises WeatherError."""
        return self._told(store, _words)

    def brief(self, store: Store) -> str:
        """The same in a sentence or two, for the briefing."""
        return self._told(store, _brief)

    def _told(self, store: Store, words) -> str:
        place = self._place(store)
        with self._lock:
            at, got = self._reports.get((place["lat"], place["lon"]), (0.0, None))
        if got is None or time.monotonic() - at >= _FRESH:
            got = self._get(self._shared.setting("weather_key"), place)
        try:
            return words(got, place["place"])
        except (KeyError, IndexError, TypeError, ValueError, AttributeError) as exc:
            log.exception("could not read the weather")
            raise WeatherError("Pirate Weather sent something I can't read.") from exc


def _brief(got: dict, place: str) -> str:
    known = lambda block, name: isinstance(block.get(name), (int, float)) and block[name] > -900
    now, today = got["currently"], got["daily"]["data"][0]
    sky = str(now.get("summary") or "").strip().lower()
    out = [f"It's {round(now['temperature'])} degrees in {place.rpartition(',')[0] or place}{': ' + sky if sky else ''}."]
    ends = [f"a {word} of {round(today[name])}" for word, name in (("high", "temperatureHigh"), ("low", "temperatureLow")) if known(today, name)]
    chance = round(today["precipProbability"] * 100) if known(today, "precipProbability") else 0
    wet = today.get("precipType") if today.get("precipType") in ("rain", "snow", "sleet", "ice") else "rain or snow"
    if ends or chance >= 20:
        out.append("Today has " + ", and ".join(filter(None, (" and ".join(ends), f"a {chance}% chance of {wet}" if chance >= 20 else ""))) + ".")
    titles = list(dict.fromkeys(str(a.get("title") or "")[:100] for a in got.get("alerts", [])))
    out += [f"Careful, there's an official alert: {title}." for title in titles[:2] if title]
    return " ".join(out)


def _words(got: dict, place: str) -> str:
    zone = ZoneInfo(got["timezone"])
    clock = lambda t, form="%I:%M %p": datetime.fromtimestamp(t, zone).strftime(form).lstrip("0")

    def num(block, name, times=1):  # they send -999 for what they don't know
        value = block.get(name)
        return round(value * times) if isinstance(value, (int, float)) and value > -900 else None

    def some(form, value):
        return "" if value is None else form.format(value)

    def wet(block):
        return some("{}% chance of " + (block.get("precipType") if block.get("precipType") in ("rain", "snow", "sleet", "ice") else "rain or snow"), num(block, "precipProbability", 100))

    line = lambda *parts: ", ".join(p for p in parts if p)
    now, days, hours = got["currently"], got["daily"]["data"], got.get("hourly", {}).get("data", [])
    out = [f"Weather in {place}. Temperatures are in Fahrenheit.",
           "Now: " + line(now.get("summary"), some("{} degrees", num(now, "temperature")), some("feels like {}", num(now, "apparentTemperature")),
                          some("humidity {}%", num(now, "humidity", 100)), some("wind {} miles an hour", num(now, "windSpeed")), some("gusts {}", num(now, "windGust")))]
    if got.get("minutely", {}).get("summary"):
        out.append("Next hour: " + got["minutely"]["summary"])
    ahead = [h for h in hours if h["time"] > now["time"]][:24:2]
    if ahead:
        out.append("Coming hours: " + "; ".join(clock(h["time"], "%I %p") + " " + line(some("{} degrees", num(h, "temperature")), h.get("summary"), wet(h)) for h in ahead))
    for n, day in enumerate(days[:8]):
        name = datetime.fromtimestamp(day["time"], zone).strftime("%A, %B ") + str(datetime.fromtimestamp(day["time"], zone).day)
        out.append({0: "Today, ", 1: "Tomorrow, "}.get(n, "") + name + ": " + line(
            str(day.get("summary", "")).rstrip("."), some("high {}", num(day, "temperatureHigh")), some("low {}", num(day, "temperatureLow")), wet(day),
            n < 2 and day.get("sunriseTime") and f"sunrise {clock(day['sunriseTime'])}", n < 2 and day.get("sunsetTime") and f"sunset {clock(day['sunsetTime'])}"))
    for alert in got.get("alerts", [])[:3]:
        out.append(f"Official alert: {str(alert.get('title', ''))[:150]}" + (f", until {clock(alert['expires'], '%A %I %p')}" if (alert.get("expires") or 0) > 0 else "")
                   + ". " + " ".join(str(alert.get("description", "")).split())[:300])
    return "\n".join(out)
