import re
from pathlib import Path

ROOT = Path(__file__).parent.parent


def test_the_app_and_the_page_agree():
    """The app switches "Hey Bob" off and on with these when it leaves the screen and comes back."""
    app = (ROOT / "android/src/io/github/thealtaran/bob/Main.java").read_text()
    page = (ROOT / "buddy/page.html").read_text()
    for name in ("closeEar", "openEar", "showWake"):
        assert f"{name}()" in app and re.search(rf"^(async )?function {name}\(\)", page, re.M)
    assert re.search(r"\blet hasWake = false, wakeOn = false\b", page) and 'localStorage.getItem("wake") === "on"' in page
    assert "<dialog" in page and "dialog[open]" in app
