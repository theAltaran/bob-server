import asyncio

import pytest
from test_accounts import body
from test_app import request, site, until  # noqa: F401

from buddy import VERSION, firmware

pytest.importorskip("numpy")
from test_box import desk  # noqa: E402, F401

BOARD = "freenove_esp32-s3_black_3-5in"


def test_the_programs_are_this_version():
    folder = firmware._FOLDER / VERSION
    assert sorted(f.name for f in folder.iterdir()) == [f"boB-{VERSION}-{BOARD}-{kind}.bin" for kind in ("full-0x0", "update-0xe000")]
    whole = (folder / f"boB-{VERSION}-{BOARD}-full-0x0.bin").read_bytes()
    assert firmware.program(BOARD) == whole[0x10000:]  # or run box/tools/release.sh


def test_only_the_right_program(tmp_path, monkeypatch):
    monkeypatch.setattr(firmware, "_FOLDER", tmp_path)
    folder = tmp_path / VERSION
    folder.mkdir()
    name = f"boB-{VERSION}-%s-update-0xe000.bin"
    (folder / (name % "a")).write_bytes(bytes(8192) + b"\xe9 boB's box, a, version 0.1. ")
    (folder / (name % "b")).write_bytes(bytes(8192) + b"\xe9 boB's box, a, version " + VERSION.encode() + b". ")
    assert [firmware.program(m) for m in ("a", "b", "c", "../a", "")] == [None] * 5


def hello(version, model=BOARD, updates=b"true"):
    return b'{"t":"hello","model":"%s","version":"%s","updates":%s}' % (model.encode(), version.encode(), updates)


async def test_a_box_is_updated_only_after_a_tap(desk):  # noqa: F811
    buddy, port, box = desk
    box.send(hello("0.6.9"), 1)
    await until(lambda: any(t["t"] == "offer" for t in box.told))
    assert [t["version"] for t in box.told if t["t"] == "offer"] == [VERSION]
    assert body((await request(port, "GET", "/account"))[1])["keys"][0]["updates"] is True
    await asyncio.sleep(0.3)
    assert box.program == b""
    box.send(b'{"t":"update"}', 1)
    whole = firmware.program(BOARD)
    await until(lambda: len(box.program) >= len(whole))
    assert box.program == whole and [t["size"] for t in box.told if t["t"] == "update"] == [len(whole)]
    box.send(b'{"t":"update"}', 1)  # twice doesn't send it twice
    buddy.broadcast("msg", buddy.store.add_message("alarm", "Tea."))  # waits until it's done
    await asyncio.sleep(0.5)
    assert box.program == whole and "talking" not in box.states()
    box.send(b'{"t":"failed","why":"bad flash"}', 1)
    await until(lambda: "talking" in box.states())


@pytest.mark.parametrize("said", [hello(VERSION), hello("0.6", updates=b"false"), hello("0.6.9", "toaster"), hello("0.6.9", "../x")])
async def test_no_offer(desk, said):  # noqa: F811
    buddy, port, box = desk
    box.send(said, 1)
    box.send(b'{"t":"update"}', 1)
    await asyncio.sleep(0.4)
    assert not any(t["t"] in ("offer", "update") for t in box.told) and box.program == b"" and not box.closed
