import pytest
from test_accounts import PASSWORD, add, body, cookie
from test_app import COOKIE, request, site  # noqa: F401

from buddy import accounts, guard
from buddy.guard import visitor

OUT, OTHER = "8.8.8.8", "9.9.9.9"  # Python counts the addresses meant for examples as private ones


@pytest.mark.parametrize("peer, told, want", [
    ("172.18.0.1", OUT, OUT), ("172.18.0.1", "", "172.18.0.1"), ("172.18.0.1", "rubbish", "172.18.0.1"), (OUT, OTHER, OUT),  # only our own proxy is believed
    ("127.0.0.1", "2001:db9:1:2:3:4:5:6", "2001:db9:1:2::/64"), ("::ffff:172.18.0.1", OUT, OUT), ("127.0.0.1", f"::ffff:{OUT}", OUT)])
def test_who_it_is(peer, told, want):
    assert visitor(peer, told) == want


async def test_guessers_are_blocked(site, monkeypatch, caplog):
    monkeypatch.setattr(accounts, "_FREE_TRIES", 99)
    monkeypatch.setattr(accounts, "_FROM_ALL", 99)
    buddy, port = site
    _, sam = await add(port, "Sam")

    async def login(address, password="wrong", name="al"):
        return await request(port, "POST", "/login", {"name": name, "password": password}, headers={"X-Real-IP": address})

    for n in range(10):
        assert (await login(OUT, name=f"name{n}"))[0] == 403
    status, raw = await login(OUT, "correct horse")
    assert status == 429 and "60 minutes" in raw
    for path, data in (("/login/code", {"ticket": "", "code": ""}), ("/login/forgot", {"who": "al"}), ("/setup", {"code": "", "name": "", "password": ""})):
        assert (await request(port, "POST", path, data, headers={"X-Real-IP": OUT}))[0] == 429
    assert (await request(port, "GET", "/account", headers={**COOKIE, "X-Real-IP": OUT}))[0] == 200  # already signed in: not affected
    assert (await login(OTHER, "correct horse"))[0] == 200
    got = body((await request(port, "GET", "/account"))[1])["blocked"]
    assert [(b["address"], b["times"]) for b in got] == [(OUT, 1)] and f"blocked {OUT}" in caplog.text
    assert body((await request(port, "GET", "/account", headers=sam))[1])["blocked"] is None
    # It outlives a restart, runs out by itself, and takes longer the second time.
    with pytest.raises(accounts.Refused):
        guard.Guard(buddy.store).check(OUT)
    now = guard.time.time()
    monkeypatch.setattr(guard.time, "time", lambda: now + 3700)
    for _ in range(10):
        assert (await login(OUT))[0] == 403
    assert "about 4 hours" in (await login(OUT))[1]
    assert (await request(port, "POST", "/people/unblock", {"address": OUT}))[0] == 200 and (await login(OUT, "correct horse"))[0] == 200


async def test_home_is_never_blocked(site, monkeypatch):
    monkeypatch.setattr(accounts, "_FREE_TRIES", 99)
    monkeypatch.setattr(accounts, "_FROM_ALL", 99)
    _, port = site
    for address in ("192.168.1.9", "", "fd00::1"):
        for _ in range(12):
            assert (await request(port, "POST", "/login", {"name": "x", "password": "wrong"}, headers={"X-Real-IP": address}))[0] == 403


async def test_a_stranger_cannot_lock_someone_out(site):
    _, port = site
    guess = lambda n: request(port, "POST", "/login", {"name": "al", "password": "wrong"}, headers={"X-Real-IP": f"8.8.4.{n}"})
    for _ in range(5):
        await guess(1)
    assert (await guess(1))[0] == 429
    assert (await request(port, "POST", "/login", {"name": "al", "password": "correct horse"}, headers={"X-Real-IP": OTHER}))[0] == 200


async def test_many_addresses_together(site):
    buddy, port = site
    known = buddy.hub.accounts.know("", 1)
    for n in range(30):
        await request(port, "POST", "/login", {"name": "AL", "password": "wrong"}, headers={"X-Real-IP": f"8.8.4.{n + 1}"})
    right = {"name": "al", "password": "correct horse"}
    assert "that name" in (await request(port, "POST", "/login", right, headers={"X-Real-IP": OTHER}))[1]
    assert (await request(port, "POST", "/login", right, headers={"X-Real-IP": OTHER, "Cookie": f"bob_known={known}"}))[0] == 200


def test_a_docker_network_that_looks_public(monkeypatch):
    routes = "Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\tMTU\neth0\t00000000\t01055AAC\t0003\t0\t0\t0\t00000000\t0\neth0\t00055AAC\t00000000\t0001\t0\t0\t0\t00FFFFFF\t0\n"
    assert visitor("172.90.5.1", OUT) == "172.90.5.1"
    monkeypatch.setattr(guard, "_OURS", guard._attached(routes))
    assert [str(n) for n in guard._OURS] == ["172.90.5.0/24"]
    assert visitor("172.90.5.1", OUT) == OUT and visitor("172.90.6.1", OUT) == "172.90.6.1"
    assert guard._near("172.90.5.1") and not guard._near(OUT)
