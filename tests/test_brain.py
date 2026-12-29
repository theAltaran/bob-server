"""The model is faked: these check what the code does with good, sloppy and made-up output."""

from datetime import datetime

import pytest

from buddy.brain import Brain, BrainError, _to_you
from buddy.store import Store

NOW = datetime(2026, 12, 28, 14, 30)


@pytest.fixture
def ask(tmp_path):
    store = Store(tmp_path / "b.db")
    brain = Brain(store, url="http://x", model="m", name="Bud")

    def run(text, *replies, **meant):
        queue = [{"intent": "chat", "subject": "", "items": [], "list": "", "facts": [], **meant}, *replies]
        brain._ask = lambda *a: queue.pop(0)
        return brain.answer(store.add_message("me", text), NOW)["reply"]

    run.store = store
    return run


def talk(reply):
    return {"reply": reply, "thought": "t", "face": "happy"}


def test_reminder_uses_the_users_words_for_the_time(ask):
    assert "“call mom” tomorrow at 5:00 PM" in ask("remind me to call mom tomorrow at 5", intent="add_reminder", subject="call mom")
    assert ask.store.reminders()[0]["due"] == datetime(2026, 12, 29, 17).timestamp()


def test_missing_time_is_asked_for_then_used(ask):
    assert "When" in ask("remind me to pay rent", intent="add_reminder", subject="pay rent")
    assert ask.store.reminders() == []
    assert "“pay rent”" in ask("10 minutes")
    assert "When" in ask("remind me to eat", intent="add_reminder", subject="eat")
    ask("never mind", talk("ok"))
    assert [r["text"] for r in ask.store.reminders()] == ["pay rent"]


def test_invented_subjects_items_and_facts_are_dropped(ask):
    assert "“water the aloe at 6pm”" in ask("remind me to water the aloe at 6pm", intent="add_reminder", subject="call mom")
    ask("add coffee to my list", intent="add_to_list", items=["coffee", "milk"], list="shopping")
    assert [i["text"] for i in ask.store.items()] == ["coffee"]
    ask("I like tea", talk("nice"), facts=["The user likes tea", "The user has two cats"])
    assert [f["text"] for f in ask.store.facts()] == ["The user likes tea"]


def test_questions_and_moods_are_not_facts(ask):
    ask("do I have a dog?", talk("no idea"), facts=["The user has a dog"])
    ask("I'm stressed about work today", talk("aw"), facts=["The user is stressed about work"])
    assert ask.store.facts() == []


def test_new_name_replaces_old_but_other_names_stay(ask):
    for fact in ("The user's name is Al", "The user's dog's name is Biscuit", "The user's name is Altaran"):
        ask.store.add_fact(fact)
    assert [f["text"] for f in ask.store.facts()] == ["The user's dog's name is Biscuit", "The user's name is Altaran"]


def test_repeated_reply_gets_another_try(ask):
    ask("hi", talk("Hello!"))
    ask.store.add_message("buddy", "Hello!")
    assert ask("yo", talk("Hello!"), talk("Hey you.")) == "Hey you."


def test_buying_something_not_listed_is_just_chat(ask):
    assert ask("I bought a car!", talk("Nice!"), intent="remove_from_list", items=["car"]) == "Nice!"


def test_empty_reply_is_an_error(ask):
    with pytest.raises(BrainError):
        ask("hi", talk(""), talk(" "))


def test_facts_read_back_naturally():
    assert [_to_you(f) for f in ("The user's name is Al", "The user loves ramen", "The user is tall", "The user watches birds", "The user has a dog")] == [
        "Your name is Al", "You love ramen", "You are tall", "You watch birds", "You have a dog"]


def test_confused_face_is_kept_for_real_confusion(ask):
    ask.store.add_message("me", "x")
    for reply, face in (("Atoms make up everything!", "happy"), ("Sorry, I don't know.", "confused")):
        brain = Brain(ask.store, url="http://x", model="m", name="Bud")
        brain._ask = lambda *a, r=reply: {"reply": r, "thought": "t", "face": "confused"}
        assert brain.chat("hi", NOW, 99)["face"] == face


def test_fact_next_to_a_question_is_saved(ask):
    ask("My name is alt.  Whats yours?", talk("boB!"), facts=["The user's name is Alt"])
    ask("I have a dog named Biscuit. Do I have a cat?", talk("no"), facts=["The user has a dog named Biscuit", "The user has a cat"])
    ask("do you remember my name?", talk("yes"), facts=["The user's name is Sam"])
    assert [f["text"] for f in ask.store.facts()] == ["The user's name is Alt", "The user has a dog named Biscuit"]


def test_name_is_saved_even_if_the_model_misses_it(ask):
    ask("hey, my name is alt and I like tea", talk("hi"))
    ask("my name is not important", talk("ok"))
    ask("what's my name?", talk("Alt"))
    assert [f["text"] for f in ask.store.facts()] == ["The user's name is Alt"]
    ask("my name's Mary Ann", talk("hi"))
    assert [f["text"] for f in ask.store.facts()] == ["The user's name is Mary Ann"]


def test_small_talk_copied_as_a_fact_is_dropped(ask):
    ask("We are giving you a voice", talk("yay"), facts=["Giving you a voice"])
    assert ask.store.facts() == []


def test_scenes_for_memory_lists_and_reminders(tmp_path):
    from pathlib import Path
    store, now = Store(tmp_path / "b.db"), NOW
    brain, seen = Brain(store, url="http://x", model="m", name="Bud"), []

    def do(text, **meant):
        queue = [{"intent": "chat", "subject": "", "items": [], "list": "", "facts": [], **meant}, talk("ok")]
        brain._ask = lambda *a: queue.pop(0)
        seen.append(brain.answer(store.add_message("me", text), now)["scene"])
        return seen[-1]

    assert do("I like tea", facts=["The user likes tea"]) == "file"
    assert do("hello") == ""
    assert do("add milk to my list", intent="add_to_list", items=["milk"], list="shopping") == "write"
    assert do("got the milk", intent="remove_from_list", items=["milk"]) == "crossoff"
    assert do("remind me to eat", intent="add_reminder", subject="eat") == ""
    assert do("in 5 minutes") == "clock"
    assert do("cancel eat", intent="cancel_reminder", subject="eat") == "toss"
    show = (Path(__file__).parent.parent / "buddy" / "show.js").read_text()
    assert all(f"    {name}:" in show for name in [*filter(None, seen), "lighton", "lightoff", "lever", "search", "alarm"])


def test_a_request_with_a_gap_is_completed_by_the_answer(ask):
    due = lambda: [(r["text"], datetime.fromtimestamp(r["due"]).strftime("%d %H:%M")) for r in ask.store.reminders()]
    clear = lambda: [ask.store.delete("reminders", r["id"]) for r in ask.store.reminders()]
    for text in ("Make a reminder.", "Can you set a reminder for me?", "I need to set a reminder", "remind me", "Remind me about something, please"):
        assert "What should I remind you about" in ask(text), text
        assert "“call mom” at 5:00 PM" in ask("To call mom at 5pm.", subject="call mom"), text
        clear()
    ask("Make a reminder")
    assert "When" in ask("Do the dishes", subject="do the dishes")
    assert "Do the dishes" in ask("Five minutes.")
    assert due() == [("Do the dishes", "28 14:35")]
    clear()
    assert "What" in ask("Set a reminder for 5pm")
    ask("Call mom", subject="call mom")
    assert due() == [("Call mom", "28 17:00")]
    clear()
    ask("Make a reminder")
    assert "And what" in ask("At 6pm")
    ask("the dentist")
    assert due() == [("the dentist", "28 18:00")]
    clear()
    ask("Make a reminder")
    ask("The dentist tomorrow at 3pm")
    assert due() == [("The dentist", "29 15:00")]
    clear()
    assert "how long" in ask("Set a timer")
    assert "Timer set" in ask("ten minutes")
    assert due() == [("timer", "28 14:40")]
    clear()
    assert "What should I add to your shopping list" in ask("Add something to my shopping list")
    ask("Milk and eggs.", items=["milk", "eggs"], list="shopping")
    assert [i["text"] for i in ask.store.items()] == ["milk", "eggs"]


def test_an_unanswered_question_is_let_go(ask):
    ask("Make a reminder")
    assert ask("never mind") == "Okay, never mind."
    assert ask("call mom at 5pm", talk("hm")) == "hm"
    ask("Make a reminder")
    assert ask("what time is it?", talk("late")) == "late"
    assert ask("call mom at 5pm", talk("hm")) == "hm"
    assert ask.store.reminders() == []
    assert "“tea” at 6:00 PM" in ask("remind me about tea at 6pm", intent="add_reminder", subject="tea")  # nothing missing
