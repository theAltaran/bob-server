import json
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from buddy.brain import Brain
from buddy.home import Home, request_in
from buddy.store import Store


@pytest.fixture
def house(tmp_path):
    """A stand-in Home Assistant, and a boB connected to it whose chat model just says "chat"."""
    asked, state = [], {"kind": "action_done", "speech": "Turned on the light", "code": None, "covers": []}

    class Fake(BaseHTTPRequestHandler):
        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            good = self.headers["Authorization"] == "Bearer good" and self.path == "/api/conversation/process"
            asked.append(data["text"])
            body = json.dumps({"response": {"response_type": state["kind"], "data": {"code": state["code"], "success": [{"name": n} for n in state["covers"]]},
                                            "speech": {"plain": {"speech": state["speech"]}}}}).encode()
            self.send_response(200 if good else 401)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a): pass

    server = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    store = Store(tmp_path / "b.db")
    brain = Brain(store, url="http://x", model="m", name="boB", home=Home(url, "good"))
    brain._ask = lambda messages, schema, t: {"intent": "chat", "subject": "", "items": [], "list": "", "facts": [],
                                              "reply": "chat", "thought": "", "face": "happy"}

    def say(text, unsure=False, allowed=True):
        return brain.answer({**store.add_message("me", text), "unsure": unsure, "home": allowed}, datetime(2026, 12, 28, 14))["reply"]

    say.asked, say.state, say.brain, say.url = asked, state, brain, url
    yield say
    server.shutdown()


@pytest.mark.parametrize("text, want", [
    ("Hey boB, can you turn on the kitchen light please?", ("turn on the kitchen light", True)),
    ("switch the fan off.", ("switch the fan off", True)), ("Set the bedroom lamp to 40%", ("Set the bedroom lamp to 40%", True)),
    ("Is the porch light on?", ("Is the porch light on", False)), ("What's the temperature in the attic?", ("What's the temperature in the attic", False)),
    ("Can you tell me which lights are on?", ("which lights are on", False)), ("check if the bar lamp is on", ("is the bar lamp on", False)),
    ("are there any lights on in the office?", ("are any lights on in the office", False)),
    ("set a timer for 10 minutes", None), ("remind me to turn off the oven at 5", None), ("add light bulbs to my list", None),
    ("I turned off my phone", None), ("what's on my mind", None), ("set an alarm for 7", None), ("how are you?", None),
])
def test_what_counts_as_about_the_house(text, want):
    assert request_in(text) == want


def test_clear_requests_go_straight_through(house):
    assert house("Turn on the kitchen light") == "Turned on the light"
    assert house.asked == ["Turn on the kitchen light"]


def test_unsure_or_big_requests_wait_for_a_yes(house):
    for text, unsure in (("turn off the fan", True), ("turn off all the lights", False), ("unlock the front door", False)):
        assert "Should I do it?" in house(text, unsure)
        assert house.asked == []
        assert "left it alone" in house("no")
    house("turn off all the lights")
    assert house("hello") == "chat" and house("yes") == "chat"  # an old question can't be answered later
    house("turn off all the lights")
    house("Yes, go ahead.")
    assert house.asked == ["turn off all the lights"]


def test_failures_never_sound_like_success(house):
    house.state.update(kind="error", code="no_intent_match", speech="Sorry, I couldn't understand that")
    assert "nothing changed" in house("turn on the flux capacitor")
    assert house("is the party on") == "chat"
    house.state.update(code="no_valid_targets", speech="Sorry, I am not aware of any device called tv")
    assert "not aware" in house("turn on the tv")
    house.brain._link = Home(house.url, "bad")
    assert "didn't accept my key" in house("turn on the tv")
    house.brain._link = Home("http://127.0.0.1:1", "good")
    assert "didn't get an answer" in house("turn on the tv")
    house.brain._link = None
    assert house("turn on the tv") == "chat"


def test_can_you_see(house):
    house.state.update(kind="query_answer", speech="No")
    assert house("Can you see the office lights?") == "Yes, I can. Are the office lights on? No."
    house("can you control my lights?")
    assert house.asked == ["are the office lights on", "are any lights on"]


def test_protected_device_is_only_changed_by_name(house):
    house.brain._link.protect = ("Tank 1",)
    for text in ("turn off all the lights", "switch everything off", "turn all lights on"):
        assert "protected" in house(text)
    assert house.asked == []
    house.state["covers"] = ["Tank 1", "Lamp"]
    assert "protected" in house("turn off the plant room lights")
    assert house.asked == ["are the plant room lights on"]
    house.state["covers"] = ["Office"]
    assert house("turn off the office lights") == "Turned on the light"
    assert "Should I do it?" in house("turn off tank1")
    house("yes")
    assert house.asked[-1] == "turn off tank1"
    house.brain._link = Home("http://127.0.0.1:1", "good", protect=("Tank 1",))
    assert "protected" in house("turn off the office lights")  # can't check, so leaves it alone


def test_rephrased_changes_are_confirmed_and_never_add_devices(house):
    house.brain._ask = lambda *a: {"request": "turn off the office lights"}
    assert "Should I do it?" in house("kill the office lights")
    assert house.asked == []
    house.brain._ask = lambda messages, schema, t: {"request": "turn off the kitchen lights", "intent": "chat", "items": [], "facts": [], "reply": "chat", "thought": "", "face": "happy"}
    assert "nothing changed" in house("kill the office lights")
    assert house.asked == []


def test_rules_and_unclear_orders_change_nothing(house):
    house.brain._link.protect = ("Tank 1",)
    assert "Protected from group commands right now: Tank 1" in house("if I say all the lights, never turn off tank1")
    house.brain._ask = lambda *a: {"request": ""}
    assert "nothing changed" in house("make the bar lamp dimmer")
    assert house.asked == []
    house.brain._ask = lambda *a: {"request": "", "intent": "chat", "items": [], "facts": [], "reply": "chat", "thought": "", "face": "happy"}
    assert house("I don't like the new lamp") == "chat"


def test_stick_figures_only_act_out_what_happened(house):
    def scene(text):
        house(text)
        return house.brain.scene
    assert scene("turn on the kitchen light") == "lighton" and scene("switch off the bar lamp") == "lightoff"
    assert scene("turn off the fan") == "lever" and scene("is the porch light on?") == "search"
    assert scene("turn off all the lights") == ""  # only asked so far
    assert scene("yes") == "lightoff"
    assert scene("remind me to eat in 5 minutes") == ""  # the stand-in model calls everything chat
    house.state.update(kind="error", code="no_valid_targets", speech="No such light")
    assert scene("turn on the kitchen light") == ""


def test_people_without_permission_never_reach_the_house(house):
    assert house("turn on the kitchen light", allowed=False) == "chat"
    assert "Should I do it?" in house("turn off all the lights")
    assert house("yes", allowed=False) == "chat"  # can't approve someone else's request
    assert house("yes") == "chat"  # and that cleared it
    assert house.asked == []
