"""Public demo mode: sample documents only, no password, limited requests."""
import re
import secrets
import time
from collections import deque

from app import config, documents, search

SAMPLES_DIR = config.PROJECT_DIR / "samples"

# Limits for everyone together, to protect the free model quota.
PER_MINUTE = 10
PER_DAY = 200
recent = deque()  # the time of each question asked in the last 24 hours


def load_samples():
    """Adds the sample files, so visitors have something to ask about."""
    for path in sorted(SAMPLES_DIR.glob("*.txt")):
        result = documents.add_document(path.name, path.read_bytes())
        search.index_document(result["id"])


def is_blocked(method, path):
    """Visitors may read and ask, but not add or delete documents."""
    if path == "/upload" or path.startswith("/arxiv"):
        return True
    return method == "DELETE" and path.startswith("/documents")


def is_question(method, path):
    return method == "POST" and (path == "/ask" or (path.startswith("/chats/") and path.endswith("/ask")))


def over_limit():
    """Counts this question. Returns True if too many were asked."""
    now = time.time()
    while recent and now - recent[0] > 24 * 3600:
        recent.popleft()
    if len(recent) >= PER_DAY or sum(now - t < 60 for t in recent) >= PER_MINUTE:
        return True
    recent.append(now)
    return False


def visitor_id(cookie):
    """A random name for each browser, so visitors do not see each other's chats."""
    if cookie and re.fullmatch(r"[0-9a-f]{32}", cookie):
        return cookie
    return secrets.token_hex(16)
