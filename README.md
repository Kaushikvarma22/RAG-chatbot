# RAG Chatbot (DocChat)

Ask questions about your PDFs, Word files, text files, images and arXiv research papers.
Answers come only from your documents, with the source page shown.

## Features

- Upload PDF, DOCX, TXT, MD and images (up to 10 files, 10 MB each)
- OCR for images and scanned PDF pages
- Hybrid search: meaning (embeddings) plus exact words (BM25)
- A separate saved chat for each document, and one across all documents
- Streaming answers, follow-up questions and saved answers for repeated questions
- Source passages with the matching sentences highlighted
- Search arXiv and add a paper with one click
- Says "No related information found" when the documents do not answer

## How it works

```
Upload:   file -> text (OCR if needed) -> chunks -> embeddings -> ChromaDB
Question: saved answer? -> hybrid search -> best chunks -> LLM -> answer + sources
```

| Part | Tool |
|---|---|
| Backend | FastAPI |
| Embeddings | FastEmbed, `BAAI/bge-small-en-v1.5` |
| Vector database | ChromaDB |
| Chat history and saved answers | SQLite |
| OCR | RapidOCR |
| LLM | Ollama `qwen3:4b-instruct` (local), or Groq |
| Frontend | HTML, CSS, JavaScript |

## Run it (Windows)

You need Python 3.13 and [Ollama](https://ollama.com).

```powershell
ollama pull qwen3:4b-instruct
python -m venv $env:USERPROFILE\.venvs\rag-chatbot
& $env:USERPROFILE\.venvs\rag-chatbot\Scripts\python.exe -m pip install -r requirements.txt
.\run.bat
```

Open http://localhost:8000.

To use Groq instead, create a `.env` file (never commit it):

```
LLM_PROVIDER=groq
GROQ_API_KEY=your-key
```

With Groq, your question and the matching parts of your documents are sent to Groq.

## Tests and accuracy

```powershell
& $env:USERPROFILE\.venvs\rag-chatbot\Scripts\python.exe -m pytest
& $env:USERPROFILE\.venvs\rag-chatbot\Scripts\python.exe eval\run_eval.py
```

Results and their limits are in [eval/REPORT.md](eval/REPORT.md).

## Deploy on Render

`Dockerfile` and `render.yaml` are included. In Render choose **New → Blueprint**, pick this
repository, and enter `GROQ_API_KEY` and `APP_PASSWORD` when asked.

On the free plan image reading is switched off (not enough memory), the app sleeps when idle,
and uploaded files and chats are lost on every restart.

## Limits

- OCR reads text in pictures; it does not describe photos. Handwriting may be misread.
- For long documents, an answer uses only the most relevant parts.
- A small local model can make mistakes, so check the cited source.
- There is one shared password and no user accounts: everyone who signs in sees the same files.
