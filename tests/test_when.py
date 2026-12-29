from datetime import datetime

import pytest

from buddy.when import next_repeat, parse_repeat, parse_when, say_when

NOW = datetime(2026, 12, 28, 14, 30)  # a Monday afternoon


@pytest.mark.parametrize("text, expected", [
    ("in 10 minutes", (28, 14, 40)), ("in an hour", (28, 15, 30)), ("in half an hour", (28, 15, 0)),
    ("in an hour and a half", (28, 16, 0)), ("in 1 hour and 15 minutes", (28, 15, 45)),
    ("set a timer for 5 mins", (28, 14, 35)), ("5 minute timer", (28, 14, 35)), ("in a couple of hours", (28, 16, 30)),
    ("at 5", (28, 17, 0)), ("at 2", (29, 14, 0)), ("at 9am", (29, 9, 0)), ("at 5:45 pm", (28, 17, 45)), ("at 17:00", (28, 17, 0)),
    ("tomorrow", (29, 9, 0)), ("tomorrow at 3", (29, 15, 0)), ("tomorrow at 8", (29, 8, 0)), ("tomorrow morning", (29, 9, 0)),
    ("tonight", (28, 20, 0)), ("tonight at 9", (28, 21, 0)), ("at noon", (29, 12, 0)), ("on wednesday at 10am", (30, 10, 0)),
    ("in 2 days at 9am", (30, 9, 0)), ("buy 2 tickets at 6pm", (28, 18, 0)),
])
def test_times(text, expected):
    due = parse_when(f"remind me to stretch {text}", NOW)
    assert (due.day, due.hour, due.minute) == expected


@pytest.mark.parametrize("text", ["remind me to buy 2 tickets", "remind me to pay rent", "I have 3 dogs", "today at 9am", "in 99999999999 days"])
def test_no_usable_time(text):
    assert parse_when(text, NOW) is None


def test_same_weekday_means_next_week_once_passed():
    assert parse_when("monday at 9am", NOW).date().isoformat() == "2027-01-04"
    assert parse_when("monday at 4pm", NOW).date() == NOW.date()


def test_repeats():
    assert parse_repeat("every day at 8") == "daily" and parse_repeat("every sunday") == "weekly" and parse_repeat("on sunday") == ""
    assert next_repeat(datetime(2026, 12, 20, 8), "daily", NOW) == datetime(2026, 12, 29, 8)
    assert say_when(datetime(2026, 12, 29, 8), NOW) == "tomorrow at 8:00 AM"
