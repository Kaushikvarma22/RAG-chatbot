"""Turns chunks into embeddings, stores them in ChromaDB and searches them."""
import math
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

import chromadb
from chromadb.config import Settings
from fastembed import TextEmbedding

from app import config, documents

CHROMA_DIR = config.PROJECT_DIR / "data" / "chroma"
MODEL_NAME = "BAAI/bge-small-en-v1.5"
# Keep the downloaded model here, so it is not lost when temp files are cleared.
MODEL_DIR = Path.home() / ".cache" / "fastembed"


# "lru_cache" means: load once, then reuse. Loading the model is slow.
@lru_cache
def get_model():
    # One thread on a small server keeps memory low.
    threads = 1 if config.ON_SERVER else None
    return TextEmbedding(MODEL_NAME, cache_dir=str(MODEL_DIR), threads=threads)


@lru_cache
def get_collection():
    """A ChromaDB collection is like a table that holds embeddings."""
    client = chromadb.PersistentClient(
        path=str(CHROMA_DIR), settings=Settings(anonymized_telemetry=False)
    )
    return client.get_or_create_collection(
        "chunks", embedding_function=None, metadata={"hnsw:space": "cosine"}
    )


def index_document(document_id):
    """Embeds a saved document's chunks. Does nothing if already done."""
    collection = get_collection()
    if collection.get(where={"document_id": document_id}, limit=1)["ids"]:
        return
    record = documents.get_document(document_id)
    texts = [chunk["text"] for chunk in record["chunks"]]
    # All chunks are embedded in batches, which is faster than one by one.
    embeddings = list(get_model().passage_embed(texts, batch_size=8 if config.ON_SERVER else 32))
    collection.upsert(
        ids=[f"{document_id}:{number}" for number in range(len(texts))],
        documents=texts,
        embeddings=embeddings,
        metadatas=[
            {"document_id": document_id, "name": record["name"], "page": chunk["page"]}
            for chunk in record["chunks"]
        ],
    )


def remove_document(document_id):
    get_collection().delete(where={"document_id": document_id})


def search(question, document_ids, top_k=4):
    """Hybrid search: combines closeness in meaning with matching exact words."""
    # Covers files that were uploaded before search existed.
    for document_id in document_ids:
        index_document(document_id)

    collection = get_collection()
    chosen = {"document_id": {"$in": document_ids}}
    question_embedding = next(iter(get_model().query_embed(question)))
    # Rank every chunk of the chosen documents (at most a few thousand).
    found = collection.query(
        query_embeddings=[question_embedding],
        n_results=len(collection.get(where=chosen, include=[])["ids"]),
        where=chosen,
    )
    texts = found["documents"][0]  # already ordered by meaning
    scores, shares = keyword_scores(question, texts)
    by_words = sorted((i for i in range(len(texts)) if scores[i] > 0), key=lambda i: -scores[i])

    # "Reciprocal rank fusion": a chunk near the top of either list ranks high.
    combined = {i: 1 / (60 + rank) for rank, i in enumerate(range(len(texts)))}
    for rank, i in enumerate(by_words):
        combined[i] += 1 / (60 + rank)

    return [
        {
            # Distance 0 means identical, so score = 1 - distance.
            "score": round(1 - found["distances"][0][i], 3),
            # True when at least half of the question's key words are in the chunk.
            "keyword": shares[i] >= 0.5,
            "name": found["metadatas"][0][i]["name"],
            "page": found["metadatas"][0][i]["page"],
            "text": texts[i],
        }
        for i in sorted(combined, key=lambda i: -combined[i])[:top_k]
    ]


# Common words that say nothing about the topic.
STOPWORDS = set(
    "a an and are as at be been by can could did do does for from had has have he her his how i in is it its "
    "me my of on or our she should tell that the their them there these they this to was we were what when "
    "where which who whom why will with would you your about give list explain describe please".split()
)


def words(text):
    return re.findall(r"[a-z0-9]+", text.lower())


def keyword_scores(question, texts):
    """BM25, the classic keyword ranking: rare words count more than common ones."""
    terms = {w for w in words(question) if w not in STOPWORDS and len(w) > 1}
    if not terms or not texts:
        return [0.0] * len(texts), [0.0] * len(texts)
    counts = [Counter(words(text)) for text in texts]
    lengths = [sum(c.values()) for c in counts]
    average = sum(lengths) / len(lengths) or 1
    scores = [0.0] * len(texts)
    for term in terms:
        containing = sum(1 for c in counts if term in c)
        rarity = math.log(1 + (len(texts) - containing + 0.5) / (containing + 0.5))
        for i, count in enumerate(counts):
            times = count[term]
            scores[i] += rarity * times * 2.5 / (times + 1.5 * (0.25 + 0.75 * lengths[i] / average))
    shares = [sum(1 for t in terms if t in c) / len(terms) for c in counts]
    return scores, shares
