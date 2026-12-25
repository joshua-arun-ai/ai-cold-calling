import pytest


@pytest.fixture(autouse=True)
def private_database(tmp_path, monkeypatch):
    """No test may touch the real data/ folder."""
    monkeypatch.setenv("CALLCENTRE_DB", str(tmp_path / "callcentre.db"))
