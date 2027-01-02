import asyncio
import re

import pytest
from test_accounts import add, body, make_key
from test_app import request, site, until  # noqa: F401

from buddy import VERSION, firmware

pytest.importorskip("numpy")
from test_box import desk, dial  # noqa: E402, F401

BOARD, SMALL = "freenove_esp32-s3_black_3-5in", "freenove_esp32-s3_black_2-8in"


def test_the_programs_are_this_version():
    folder = firmware._FOLDER / VERSION
    assert sorted(f.name for f in folder.glob("*.bin")) == [f"boB-{VERSION}-{board}-{kind}.bin" for board in sorted(firmware.MODELS) for kind in ("full-0x0", "update-0xe000")]
    for board in firmware.MODELS:  # or run box/tools/release.sh
        assert firmware.program(board) == (folder / f"boB-{VERSION}-{board}-full-0x0.bin").read_bytes()[0x10000:]
    assert firmware.program(BOARD) != firmware.program(SMALL)
    ini = (firmware._FOLDER.parent / "box/platformio.ini").read_text()
    assert set(re.findall(r"^\[env:(.+)\]", ini, re.M)) == set(firmware.MODELS)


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


async def boxes(port, headers=None):
    return body((await request(port, "GET", "/account", headers=headers))[1])["boxes"]


@pytest.mark.parametrize("board", [BOARD, SMALL])
async def test_a_box_is_updated_only_after_a_tap(desk, board):  # noqa: F811
    buddy, port, box = desk
    box.send(hello("0.7.4", board), 1)
    await until(lambda: buddy.hub.boxes_known())
    box.send(b'{"t":"update"}', 1)  # not sent to it yet
    await asyncio.sleep(0.2)
    assert not any(t["t"] in ("offer", "update") for t in box.told)
    known = (await boxes(port))[0]
    assert (known["update"], known["version"], known["model"], known["on"]) == ("ready", "0.7.4", firmware.MODELS[board], True)
    assert (await request(port, "POST", "/boxes/send", {"id": known["id"]}))[0] == 200
    await until(lambda: any(t["t"] == "offer" for t in box.told))
    assert [t["version"] for t in box.told if t["t"] == "offer"] == [VERSION]
    assert (await boxes(port))[0]["update"] == "asking"
    await asyncio.sleep(0.3)
    assert box.program == b""
    box.send(b'{"t":"update"}', 1)
    whole = firmware.program(board)
    await until(lambda: len(box.program) >= len(whole))
    assert (await boxes(port))[0]["update"] == "updating" and [t["model"] for t in box.told if t["t"] == "update"] == [board]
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
    buddy.hub.fleet.send(None)
    box.send(said, 1)
    box.send(b'{"t":"update"}', 1)
    await asyncio.sleep(0.4)
    assert not any(t["t"] in ("offer", "update") for t in box.told) and box.program == b"" and not box.closed


async def test_one_box_first_and_then_the_rest(desk):  # noqa: F811
    buddy, port, box = desk
    offers = lambda b: [t["version"] for t in b.told if t["t"] == "offer"]
    sam_id, sam = await add(port, "Sam", ["devices"])
    other = await dial(port, await make_key(port, headers=sam))
    box.send(hello("0.7.4"), 1)
    other.send(hello("0.7.4", SMALL), 1)
    await until(lambda: len(buddy.hub.boxes_known()) == 2)
    mine, theirs = await boxes(port)
    assert (mine["owner"], theirs["owner"]) == ("Al", "Sam")
    assert [b["id"] for b in await boxes(port, sam)] == [theirs["id"]]  # not an admin: only their own
    for data in ({"id": theirs["id"]}, {"all": True}):
        assert (await request(port, "POST", "/boxes/send", data, headers=sam))[0] == 403
    assert (await request(port, "POST", "/boxes/send", {"id": 999}))[0] == 404
    assert (await request(port, "POST", "/boxes/send", {"id": mine["id"]}))[0] == 200
    await until(lambda: offers(box))
    await asyncio.sleep(0.2)
    assert offers(other) == []
    other.writer.close()  # off while it's sent to all: asked when it's back
    await until(lambda: len(buddy.hub.boxes) == 1)
    assert (await request(port, "POST", "/boxes/send", {"all": True}))[0] == 200
    assert [b["update"] for b in await boxes(port)] == ["asking", "queued"]
    third = await dial(port, await make_key(port, headers=sam))  # never seen before
    third.send(hello("0.7.4", SMALL), 1)
    await until(lambda: offers(third))
    assert offers(box) == [VERSION]  # asked once
    third.writer.close()
    await until(lambda: len(buddy.hub.boxes) == 1)
    assert (await request(port, "POST", "/people/delete", {"id": sam_id}))[0] == 200
    assert [b["id"] for b in await boxes(port)] == [mine["id"]]


async def test_an_update_nobody_has_to_tap(desk):  # noqa: F811
    buddy, port, box = desk
    offers = lambda b: [t.get("now", False) for t in b.told if t["t"] == "offer"]
    box.send(hello("0.9.2"), 1)
    await until(lambda: buddy.hub.boxes_known())
    known = (await boxes(port))[0]
    _, sam = await add(port, "Sam", ["devices"])
    assert not known["pushes"] and (await request(port, "POST", "/boxes/send", {"id": known["id"], "now": True}))[0] == 409  # too old
    assert (await request(port, "POST", "/boxes/send", {"id": known["id"], "now": True}, headers=sam))[0] == 403
    assert (await request(port, "POST", "/boxes/send", {"all": True, "now": True}))[0] == 200
    await until(lambda: offers(box) == [False])  # so this one asks
    assert (await boxes(port))[0]["update"] == "asking"
    box.send(hello("0.9.2.1.5"), 1)
    await until(lambda: offers(box) == [False, True])
    assert (await boxes(port))[0]["update"] == "pushing"
    box.send(b'{"t":"update"}', 1)
    await until(lambda: len(box.program) >= len(firmware.program(BOARD)))
    assert (await boxes(port))[0]["update"] == "updating"
    box.send(b'{"t":"failed","why":"bad flash"}', 1)
    await until(lambda: not any(b.updating for b in buddy.hub.boxes))
    assert (await boxes(port))[0]["update"] == "asking"  # not again and again


def test_which_versions_can_be_pushed_to_and_how_often(tmp_path):
    from buddy.fleet import Fleet, can_push
    from buddy.store import Store
    assert [v for v in ("0.6", "0.9.2", "0.9.2.1", "0.9.2.10", "0.9.3", "1.0", "", "x", "0.9.x") if can_push(v)] == ["0.9.2.1", "0.9.2.10", "0.9.3", "1.0"]
    fleet = Fleet(Store(tmp_path / "a.db"))
    for key in (1, 2):
        fleet.seen(key, BOARD, "0.9.2.1", True)
    fleet.push(1)
    assert (fleet.pushed(1), fleet.pushed(2), fleet.sent(2)) == (True, False, False)
    fleet.push(None)
    assert fleet.pushed(2) and not fleet.pushed(0)
    fleet.tried(1), fleet.tried(1)
    assert fleet.pushed(1)
    fleet.tried(1)
    assert not fleet.pushed(1) and fleet.sent(1) and fleet.pushed(2)
