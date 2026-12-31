"""Saves chats and past answers in a small SQLite database (a single file)."""
import json
import sqlite3
from contextlib import contextmanager

from app import config, store

DB_PATH = config.PROJECT_DIR / "data" / "history.db"


@contextmanager
def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH)
    try:
        db.execute(
            "CREATE TABLE IF NOT EXISTS messages "
            "(id INTEGER PRIMARY KEY, chat_id TEXT, role TEXT, text TEXT, sources TEXT)"
        )
        db.execute("CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, answer TEXT, sources TEXT)")
        with db:  # saves the changes if nothing went wrong
            yield db
    finally:
        db.close()


def get_messages(chat_id):
    if config.DEMO_MODE:  # online, chats are kept in the account database
        return store.get_messages(chat_id)
    with connect() as db:
        rows = db.execute(
            "SELECT role, text, sources FROM messages WHERE chat_id = ? ORDER BY id", (chat_id,)
        ).fetchall()
    return [{"role": role, "text": text, "sources": json.loads(sources)} for role, text, sources in rows]


def add_exchange(chat_id, question, answer, sources):
    """Saves one question and its answer."""
    if config.DEMO_MODE:
        return store.add_exchange(chat_id, question, answer, sources)
    with connect() as db:
        db.executemany(
            "INSERT INTO messages (chat_id, role, text, sources) VALUES (?, ?, ?, ?)",
            [(chat_id, "user", question, "[]"), (chat_id, "bot", answer, json.dumps(sources))],
        )


def clear_chat(chat_id):
    if config.DEMO_MODE:
        return store.clear_chat(chat_id)
    with connect() as db:
        db.execute("DELETE FROM messages WHERE chat_id = ?", (chat_id,))


def get_cached(key):
    with connect() as db:
        row = db.execute("SELECT answer, sources FROM cache WHERE key = ?", (key,)).fetchone()
    return {"answer": row[0], "sources": json.loads(row[1])} if row else None


def save_cached(key, answer, sources):
    with connect() as db:
        db.execute("INSERT OR REPLACE INTO cache VALUES (?, ?, ?)", (key, answer, json.dumps(sources)))


def clear_cache():
    with connect() as db:
        db.execute("DELETE FROM cache")
