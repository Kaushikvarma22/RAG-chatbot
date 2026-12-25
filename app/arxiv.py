"""Finds research papers on arXiv (free, no key needed) and downloads them."""
import re
import xml.etree.ElementTree as ET

import httpx

from app import documents

ATOM = {"a": "http://www.w3.org/2005/Atom"}
# Paper ids look like 2401.12345v2, or cs/0112017 for old papers.
PAPER_ID = re.compile(r"(\d{4}\.\d{4,5}|[a-z\-]+(\.[A-Z]{2})?/\d{7})(v\d+)?")


class ArxivError(Exception):
    pass


def _clean(text):
    return " ".join((text or "").split())


def search_papers(query, limit=8):
    terms = " AND ".join(f"all:{word}" for word in re.findall(r"[\w\-]+", query))
    if not terms:
        return []
    try:
        response = httpx.get(
            "https://export.arxiv.org/api/query",
            params={"search_query": terms, "max_results": limit, "sortBy": "relevance"},
            timeout=30,
        )
        response.raise_for_status()
        feed = ET.fromstring(response.text)
    except (httpx.HTTPError, ET.ParseError):
        raise ArxivError("arXiv did not respond. Wait a few seconds and try again.")
    papers = []
    for entry in feed.findall("a:entry", ATOM):
        paper_id = entry.findtext("a:id", "", ATOM).split("/abs/")[-1]
        if not PAPER_ID.fullmatch(paper_id):
            continue
        papers.append({
            "id": paper_id,
            "title": _clean(entry.findtext("a:title", "", ATOM)),
            "authors": [_clean(a.findtext("a:name", "", ATOM)) for a in entry.findall("a:author", ATOM)][:3],
            "year": entry.findtext("a:published", "", ATOM)[:4],
            "summary": _clean(entry.findtext("a:summary", "", ATOM)),
        })
    return papers


def download_pdf(paper_id):
    # Checking the id means this function can only ever download from arXiv.
    if not PAPER_ID.fullmatch(paper_id):
        raise ArxivError("That is not a valid arXiv paper id.")
    data = bytearray()
    try:
        with httpx.stream(
            "GET", f"https://arxiv.org/pdf/{paper_id}", follow_redirects=True, timeout=60
        ) as response:
            response.raise_for_status()
            for piece in response.iter_bytes():
                data += piece
                if len(data) > documents.MAX_BYTES:
                    raise ArxivError("This paper is larger than 10 MB.")
    except httpx.HTTPError:
        raise ArxivError("Could not download the paper from arXiv.")
    return bytes(data)
