"""Turn phrases like "in 10 minutes" or "tomorrow at 9" into a time.

Done in code, not by the language model: small models get clock arithmetic wrong, and a
reminder at the wrong time is worse than being asked "when?".
"""

import re
from datetime import datetime, timedelta

_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
          "eight": 8, "nine": 9, "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30, "forty five": 45, "couple of": 2}
_NUM = r"(\d+(?:\.\d+)?|" + "|".join(sorted(_WORDS, key=len, reverse=True)) + ")"
_UNIT = r"(seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|weeks?)"
_SPAN = rf"{_NUM}\s*{_UNIT}"
_RELATIVE = re.compile(rf"\b(?:in|for)\s+(?:about\s+|a\s+(?=couple))?{_SPAN}(?:\s*(?:and|,)?\s*{_SPAN})?\b")
_TIMER = re.compile(rf"\b{_SPAN}\s+timer\b")
_HALF_HOUR = re.compile(r"\b(?:in|for) half an hour\b")
_AND_HALF = re.compile(r"\b(?:in|for) (?:an|one|1) hour and a half\b")
_DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_CLOCK = re.compile(r"\b(?:(at|by|around)\s+)?(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?|o'?clock)?(?![\w:%$])")
_PARTS = {"morning": 9, "noon": 12, "lunchtime": 12, "afternoon": 15, "evening": 18, "tonight": 20, "night": 20, "midnight": 0}


def _span(number: str, unit: str) -> timedelta:
    n = _WORDS.get(number) or float(number)
    seconds = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}[unit[0]]
    return timedelta(seconds=n * seconds)


def parse_repeat(text: str) -> str:
    """"daily", "weekly" or "" for a one-off."""
    t = text.lower()
    if re.search(r"\b(every ?day|daily|every (morning|afternoon|evening|night)|each day)\b", t):
        return "daily"
    if re.search(rf"\b(every week|weekly|(every|each) ({'|'.join(_DAYS)}))\b", t):
        return "weekly"
    return ""


def _clock(text: str) -> tuple[int, int, bool] | None:
    """(hour, minute, am_pm_known) for the first thing that is clearly a time of day."""
    for m in _CLOCK.finditer(text):
        lead, hour, minute, suffix = m.group(1), int(m.group(2)), int(m.group(3) or 0), (m.group(4) or "")
        if not (lead or m.group(3) or suffix) or hour > 23 or minute > 59:
            continue  # a bare number ("buy 2 tickets") is not a time
        if suffix[:1] in ("a", "p"):
            if not 1 <= hour <= 12:
                continue
            return hour % 12 + (12 if suffix[0] == "p" else 0), minute, True
        return hour, minute, hour == 0 or hour > 12
    return None


def parse_when(text: str, now: datetime) -> datetime | None:
    """The future time `text` refers to, or None if it doesn't name one."""
    t = text.lower().replace("’", "'")
    try:
        if _AND_HALF.search(t):
            return now + timedelta(minutes=90)
        if _HALF_HOUR.search(t):
            return now + timedelta(minutes=30)
        m = _RELATIVE.search(t)
        if m:
            delta = _span(m[1], m[2]) + (_span(m[3], m[4]) if m[3] else timedelta())
            clock = _clock(t[: m.start()] + " " + t[m.end():]) if m[2][0] in "dw" else None
            due = now + delta
            return due.replace(hour=clock[0], minute=clock[1], second=0, microsecond=0) if clock else due
        m = _TIMER.search(t)
        if m:
            return now + _span(m[1], m[2])
    except OverflowError:
        return None

    day = None
    if re.search(r"\btomorrow\b", t):
        day = now + timedelta(days=1)
    else:
        for i, name in enumerate(_DAYS):
            if re.search(rf"\b{name}\b", t):
                day = now + timedelta(days=(i - now.weekday()) % 7 or 7)
                if (i - now.weekday()) % 7 == 0 and "next" not in t:
                    day = now  # said on that same weekday: today if the time is still ahead
                break
    part = next((p for p in _PARTS if re.search(rf"\b{p}\b", t)), None)
    clock = _clock(t)
    today_named = re.search(r"\btoday\b", t) is not None
    if clock is None and part is None and (day is None or day == now):
        if day is None:
            return None
        day = now + timedelta(days=7)
    if clock:
        hour, minute, known = clock
        if not known:
            if part in ("afternoon", "evening", "tonight", "night") and hour < 12:
                hour += 12
            elif part is None and hour < 12:
                if day is not None and day != now:
                    hour += 12 if hour < 7 else 0  # "tomorrow at 3" means the afternoon
                elif now.replace(hour=hour, minute=minute, second=0, microsecond=0) <= now:
                    hour += 12  # "at 5", said after 5am: the next 5 o'clock
    else:
        hour, minute = (_PARTS[part] if part else 9), 0
    due = (day or now).replace(hour=hour, minute=minute, second=0, microsecond=0)
    if due <= now:
        if today_named:
            return None
        due += timedelta(days=7 if day is not None else 1)
    return due


def next_repeat(due: datetime, repeat: str, now: datetime) -> datetime:
    step = timedelta(days=7 if repeat == "weekly" else 1)
    while due <= now:
        due += step
    return due


def say_when(due: datetime, now: datetime) -> str:
    clock = due.strftime("%I:%M %p").lstrip("0")
    days = (due.date() - now.date()).days
    if days == 0:
        return f"at {clock}"
    if days == 1:
        return f"tomorrow at {clock}"
    if days < 7:
        return f"on {due:%A} at {clock}"
    return f"on {due:%A, %B} {due.day} at {clock}"
