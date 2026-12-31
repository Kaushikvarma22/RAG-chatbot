"""Shared setup for the tests. Run them all with: pytest"""
import pytest
from fastapi.testclient import TestClient

from app import config, documents, history, llm, search, store
from app.main import app


class FakeLLM:
    """Stands in for the real model, so tests are fast and always the same."""

    def __init__(self):
        self.reply = "The rent is 15000 rupees. [1]"
        self.calls = 0

    def __call__(self, system, user):
        self.calls += 1
        yield self.reply


@pytest.fixture
def fake_llm(monkeypatch):
    fake = FakeLLM()
    monkeypatch.setattr(llm, "stream_llm", fake)
    return fake


@pytest.fixture
def client(tmp_path, monkeypatch, fake_llm):
    # Use a temporary folder, so tests never touch your real documents.
    monkeypatch.setattr(documents, "DATA_DIR", tmp_path / "documents")
    monkeypatch.setattr(search, "CHROMA_DIR", tmp_path / "chroma")
    monkeypatch.setattr(history, "DB_PATH", tmp_path / "history.db")
    monkeypatch.setattr(config, "STORE_PATH", tmp_path / "store.db")
    store.setup()
    search.get_collection.cache_clear()
    yield TestClient(app)
    search.get_collection.cache_clear()
