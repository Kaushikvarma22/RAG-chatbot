"""Public demo mode: no password, private uploads for each visitor, limited requests."""
import re
import secrets
import time
from collections import deque

from app import config, documents, search

SAMPLES_DIR = config.PROJECT_DIR / "samples"

# Limits per visitor, so one visitor cannot use up everyone's share,
# and higher limits for everyone together, to protect the free quota.
LIMITS = {"question": (10, 60), "upload": (5, 20)}   # (per minute, per day)
TOTAL = {"question": (30, 400), "upload": (15, 150)}
recent = {kind: {} for kind in LIMITS}  # visitor -> times in the last 24 hours
totals = {kind: deque() for kind in LIMITS}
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


def forget_old(times, now):
    while times and now - times[0] > 24 * 3600:
        times.popleft()


def too_many(times, limits, now):
    per_minute, per_day = limits
    return len(times) >= per_day or sum(now - t < 60 for t in times) >= per_minute


def over_limit(kind, visitor):
    """True if this visitor, or everyone together, has sent too many requests."""
    now = time.time()
    for other in [v for v, t in recent[kind].items() if not t or now - t[-1] > 24 * 3600]:
        del recent[kind][other]  # visitors who left
    mine = recent[kind].setdefault(visitor, deque())
    forget_old(mine, now)
    forget_old(totals[kind], now)
    return too_many(mine, LIMITS[kind], now) or too_many(totals[kind], TOTAL[kind], now)


def record(kind, visitor):
    """Counts one finished request. Rejected requests are not counted."""
    recent[kind].setdefault(visitor, deque()).append(time.time())
    totals[kind].append(time.time())


def clear_limits():
    for kind in LIMITS:
        recent[kind].clear()
        totals[kind].clear()


def visitor_id(cookie):
    """A random name for each browser, so visitors do not see each other's chats."""
    if cookie and re.fullmatch(r"[0-9a-f]{32}", cookie):
        return cookie
    return secrets.token_hex(16)
