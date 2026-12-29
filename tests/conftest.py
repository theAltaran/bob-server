import pytest

from buddy import accounts


@pytest.fixture(autouse=True)
def quick_passwords(monkeypatch):
    monkeypatch.setattr(accounts, "_COST", (4, 8, 1))
