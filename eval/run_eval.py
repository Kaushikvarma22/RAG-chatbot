"""Measures accuracy on made-up sample documents. Run: python eval/run_eval.py

It uses a temporary folder, so your own documents are never touched.
"""
import json
import re
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(EVAL_DIR.parent))

from app import answer, arxiv, config, documents, history, llm, search  # noqa: E402


def contains(text, options):
    """True if any of the "a|b|c" options appears as a whole word or number."""
    return any(re.search(rf"(?<![\w.]){re.escape(option)}(?![\d])", text) for option in options.split("|"))


def main():
    tmp = Path(tempfile.mkdtemp())
    documents.DATA_DIR = tmp / "documents"
    search.CHROMA_DIR = tmp / "chroma"
    history.DB_PATH = tmp / "history.db"
    ids = []
    for path in sorted((EVAL_DIR / "documents").glob("*.txt")):
        ids.append(documents.add_document(path.name, path.read_bytes())["id"])
        search.index_document(ids[-1])
    # A real, long research paper (downloaded from arXiv) makes search harder.
    paper = arxiv.download_pdf("1706.03762")
    ids.append(documents.add_document("attention.pdf", paper)["id"])
    search.index_document(ids[-1])
    llm.warm_up()

    questions = json.loads((EVAL_DIR / "questions.json").read_text(encoding="utf-8"))
    results, seconds = [], []
    for item in questions:
        start = time.time()
        reply = answer.answer_question(item["question"], ids)  # searches all documents
        seconds.append(time.time() - start)
        text = reply["answer"].lower()
        if item["expect"] is None:
            correct = reply["answer"] == answer.NOT_FOUND
            sourced = None
        else:
            correct = text != answer.NOT_FOUND.lower() and all(contains(text, e) for e in item["expect"])
            sourced = any(s["name"] == item["source"] for s in reply["sources"])
        results.append({**item, "answer": reply["answer"], "correct": correct, "sourced": sourced})
        print("PASS" if correct else "FAIL", item["question"], "->", reply["answer"][:90])

    real = [r for r in results if r["expect"] is not None]
    fake = [r for r in results if r["expect"] is None]
    model = config.GROQ_MODEL if config.LLM_PROVIDER == "groq" else config.OLLAMA_MODEL
    failures = [r for r in results if not r["correct"]]
    report = f"""# Accuracy report

Date: {date.today():%d %B %Y}. Model: `{model}`. Embeddings: `{search.MODEL_NAME}`.

| Measure | Result |
|---|---|
| Correct answers to answerable questions | {sum(r['correct'] for r in real)}/{len(real)} |
| Correct document cited | {sum(r['sourced'] for r in real)}/{len(real)} |
| Unanswerable questions correctly refused | {sum(r['correct'] for r in fake)}/{len(fake)} |
| Average time per question | {sum(seconds) / len(seconds):.1f} s |

This is a small test on {len(ids) - 1} short, made-up documents and one research paper
("Attention Is All You Need"), {len(questions)} questions in total. An answer counts as
correct when it contains the expected fact, so it is a basic check, not a full quality review.
Real documents, especially long or scanned ones, will likely score lower.
"""
    if failures:
        report += "\n## Missed questions\n\n" + "".join(
            f"- **{r['question']}** answered: {r['answer']}\n" for r in failures
        )
    (EVAL_DIR / "REPORT.md").write_text(report, encoding="utf-8")
    print("\n" + report)


if __name__ == "__main__":
    main()
