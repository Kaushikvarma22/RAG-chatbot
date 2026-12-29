"""Public demo mode: no password, private uploads for each visitor, limited requests."""
import re
import secrets
import time
from collections import deque

from app import config, documents, search

SAMPLES_DIR = config.PROJECT_DIR / "samples"

# Limits for everyone together, to protect the free server and model quota.
LIMITS = {"question": (10, 200), "upload": (5, 50)}  # (per minute, per day)
recent = {kind: deque() for kind in LIMITS}  # times of the last 24 hours
KEEP_SECONDS = 2 * 3600  # visitor uploads are removed after this
MAX_UPLOADS = 20         # kept at once, for all visitors together


def load_samples():
    """Adds the sample files, so visitors have something to ask about."""
    for path in sorted(SAMPLES_DIR.glob("*.txt")):
        result = documents.add_document(path.name, path.read_bytes())
        search.index_document(result["id"])


def remove_old_uploads():
    uploads = [documents.DATA_DIR / f"{doc['id']}.json"
               for doc in documents.list_documents() if doc.get("owner")]
    uploads.sort(key=lambda path: path.stat().st_mtime, reverse=True)  # newest first
    for number, path in enumerate(uploads):
        if number >= MAX_UPLOADS - 1 or time.time() - path.stat().st_mtime > KEEP_SECONDS:
            documents.delete_document(path.stem)
            search.remove_document(path.stem)


def kind_of(method, path):
    """Which limit a request counts towards, if any."""
    if method == "POST" and (path == "/ask" or (path.startswith("/chats/") and path.endswith("/ask"))):
        return "question"
    if (method == "POST" and path in ("/upload", "/arxiv/add")) or path == "/arxiv":
        return "upload"
    return None


def over_limit(kind):
    """Counts this request. Returns True if there were too many."""
    per_minute, per_day = LIMITS[kind]
    times = recent[kind]
    now = time.time()
    while times and now - times[0] > 24 * 3600:
        times.popleft()
    if len(times) >= per_day or sum(now - t < 60 for t in times) >= per_minute:
        return True
    times.append(now)
    return False


def visitor_id(cookie):
    """A random name for each browser, so visitors do not see each other's chats."""
    if cookie and re.fullmatch(r"[0-9a-f]{32}", cookie):
        return cookie
    return secrets.token_hex(16)
