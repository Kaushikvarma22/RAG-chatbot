"""Keeps accounts, their documents and chats in a database that survives restarts.

Online, DATABASE_URL points to a Postgres database. Without it, a local SQLite file is used.
"""
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager

from app import config

SESSION_DAYS = 30
USERNAME = re.compile(r"[A-Za-z0-9_]{3,30}")
# One open Postgres connection, reused. Opening a new one on every request was slow.
_lock = threading.Lock()
_pg = None
# Recent logins, so the same browser is not checked in the database on every click.
_known = {}
_chats = {}
CACHE_SECONDS = 120


def postgres():
    return bool(config.DATABASE_URL)


def _postgres():
    """Returns the shared Postgres connection, opening it only when needed."""
    global _pg
    import psycopg
    if _pg is None or _pg.closed:
        _pg = psycopg.connect(config.DATABASE_URL, connect_timeout=10)
    return _pg


def _drop_postgres():
    global _pg
    if _pg is not None:
        try:
            _pg.close()
        except Exception:
            pass
        _pg = None


@contextmanager
def connect():
    if postgres():
        with _lock:
            db = _postgres()
            try:
                yield db
                db.commit()
            except Exception:
                try:
                    db.rollback()
                except Exception:
                    pass
                _drop_postgres()
                raise
    else:
        config.STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(config.STORE_PATH)
        try:
            yield db
            db.commit()
        finally:
            db.close()


def run(db, sql, values=()):
    # Postgres writes %s where SQLite writes ?.
    return db.execute(sql.replace("?", "%s") if postgres() else sql, values)


def setup():
    _known.clear()
    _chats.clear()
    blob = "BYTEA" if postgres() else "BLOB"
    serial = "SERIAL PRIMARY KEY" if postgres() else "INTEGER PRIMARY KEY"
    with connect() as db:
        run(db, "CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY, username TEXT UNIQUE, "
                "salt TEXT, password TEXT, created REAL)")
        run(db, "CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, user_id TEXT, expires REAL)")
        run(db, f"CREATE TABLE IF NOT EXISTS documents (id TEXT PRIMARY KEY, owner TEXT, name TEXT, "
                f"record TEXT, file {blob}, saved REAL)")
        run(db, f"CREATE TABLE IF NOT EXISTS messages (id {serial}, chat_id TEXT, role TEXT, "
                "text TEXT, sources TEXT)")
        run(db, "CREATE INDEX IF NOT EXISTS messages_chat ON messages (chat_id)")


# ---------- Accounts ----------

def hash_password(password, salt):
    # Slow on purpose, so stolen hashes are hard to guess.
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 200_000).hex()


def create_user(username, password):
    """Creates an account. Returns its id, or None if the name is taken."""
    if not USERNAME.fullmatch(username):
        raise ValueError("Use 3 to 30 letters, numbers or _ for the username.")
    if not 8 <= len(password) <= 200:
        raise ValueError("The password must be 8 to 200 characters.")
    salt = secrets.token_hex(16)
    user_id = secrets.token_hex(8)
    try:
        with connect() as db:
            run(db, "INSERT INTO users VALUES (?, ?, ?, ?, ?)",
                (user_id, username.lower(), salt, hash_password(password, salt), time.time()))
    except Exception as error:  # the UNIQUE rule on username
        if "unique" in str(error).lower() or "duplicate" in str(error).lower():
            return None
        raise
    return user_id


def check_login(username, password):
    """Returns the user id if the username and password match."""
    with connect() as db:
        row = run(db, "SELECT id, salt, password FROM users WHERE username = ?", (username.lower(),)).fetchone()
    if row and hmac.compare_digest(hash_password(password, row[1]), row[2]):
        return row[0]
    return None


def start_session(user_id):
    token = secrets.token_hex(32)
    with connect() as db:
        run(db, "DELETE FROM sessions WHERE expires < ?", (time.time(),))
        run(db, "INSERT INTO sessions VALUES (?, ?, ?)", (token, user_id, time.time() + SESSION_DAYS * 86400))
    return token


def session_user(token):
    """Returns (user id, username) for a valid session cookie, else None."""
    if not token or not re.fullmatch(r"[0-9a-f]{64}", token):
        return None
    cached = _known.get(token)
    if cached and cached[0] > time.time():
        return cached[1]
    with connect() as db:
        row = run(db, "SELECT users.id, users.username FROM sessions JOIN users ON users.id = sessions.user_id "
                      "WHERE token = ? AND expires > ?", (token, time.time())).fetchone()
    if not row:
        _known.pop(token, None)
        return None
    user = tuple(row)
    _known[token] = (time.time() + CACHE_SECONDS, user)
    return user


def end_session(token):
    if token:
        _known.pop(token, None)
        with connect() as db:
            run(db, "DELETE FROM sessions WHERE token = ?", (token,))


# ---------- Documents ----------

def save_document(record, data):
    with connect() as db:
        run(db, "DELETE FROM documents WHERE id = ?", (record["id"],))
        run(db, "INSERT INTO documents VALUES (?, ?, ?, ?, ?, ?)",
            (record["id"], record["owner"], record["name"], json.dumps(record), data, time.time()))


def delete_document(document_id):
    with connect() as db:
        run(db, "DELETE FROM documents WHERE id = ?", (document_id,))


def count_documents():
    with connect() as db:
        return run(db, "SELECT COUNT(*) FROM documents").fetchone()[0]


def all_documents():
    """Every saved document, as (record, original file)."""
    with connect() as db:
        rows = run(db, "SELECT record, file FROM documents ORDER BY saved").fetchall()
    return [(json.loads(record), bytes(data)) for record, data in rows]


# ---------- Chats ----------

def _copy_messages(messages):
    return [{"role": item["role"], "text": item["text"], "sources": list(item["sources"])} for item in messages]


def get_messages(chat_id):
    if chat_id in _chats:
        return _copy_messages(_chats[chat_id])
    with connect() as db:
        rows = run(db, "SELECT role, text, sources FROM messages WHERE chat_id = ? ORDER BY id", (chat_id,)).fetchall()
    messages = [{"role": role, "text": text, "sources": json.loads(sources)} for role, text, sources in rows]
    _chats[chat_id] = messages
    return _copy_messages(messages)


def add_exchange(chat_id, question, answer, sources):
    with connect() as db:
        run(db, "INSERT INTO messages (chat_id, role, text, sources) VALUES (?, ?, ?, ?)",
            (chat_id, "user", question, "[]"))
        run(db, "INSERT INTO messages (chat_id, role, text, sources) VALUES (?, ?, ?, ?)",
            (chat_id, "bot", answer, json.dumps(sources)))
    if chat_id in _chats:
        _chats[chat_id].extend([
            {"role": "user", "text": question, "sources": []},
            {"role": "bot", "text": answer, "sources": list(sources)},
        ])


def clear_chat(chat_id):
    _chats.pop(chat_id, None)
    with connect() as db:
        run(db, "DELETE FROM messages WHERE chat_id = ?", (chat_id,))
