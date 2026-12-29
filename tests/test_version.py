import re
from pathlib import Path

import pytest
from test_accounts import body
from test_app import request, site, until  # noqa: F401

from buddy import VERSION

pytest.importorskip("numpy")
from test_box import desk  # noqa: E402, F401

ROOT = Path(__file__).parent.parent


def test_the_server_and_box_match():
    assert re.search(r'#define VERSION "(.*)"', (ROOT / "box/src/version.h").read_text())[1] == VERSION
    assert re.search(r"^## (\S+)", (ROOT / "CHANGELOG.md").read_text(), re.M)[1] == VERSION


@pytest.mark.parametrize("told, version", [(b'"%s"' % VERSION.encode(), VERSION), (b'"6"', "0.6"), (b'"0.1"', "0.1"), (b"null", "0.1"), (b'"<b>"', "0.1")])
async def test_a_box_that_does_not_match_says_so(desk, told, version):  # noqa: F811
    buddy, port, box = desk
    box.send(b'{"t":"hello","version":' + told + b"}", 1)
    await until(lambda: any(b.version for b in buddy.hub.boxes))
    box.send(b"", 9)
    account = body((await request(port, "GET", "/account"))[1])
    assert account["version"] == VERSION and account["boxes"][0]["version"] == version
    await until(lambda: version == VERSION or any("update me" in t.get("note", "") for t in box.told))
    assert version != VERSION or not any(t.get("note") for t in box.told)
