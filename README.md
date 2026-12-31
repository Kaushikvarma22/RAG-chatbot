# DocChat: a RAG chatbot for your documents

**[Try the live demo](https://rag-chatbot-knve.onrender.com)**: create a free account, then use the sample documents or upload your own. The free server may take about a minute to wake up.

Ask questions about PDFs, Word files, images and research papers, and get answers **only from those
files**, using only what they contain. If the answer is not there, it says so.

**Python · FastAPI · ChromaDB · FastEmbed · SQLite · Ollama / Groq · Docker · Render**

![Home screen with the upload menu](docs/home.png)

## Highlights

- **Hybrid search:** meaning (vector embeddings) and exact words (BM25), merged with reciprocal rank fusion
- **Grounded answers:** answers from your files only, with refusal when nothing relevant is found
- **Many inputs:** PDF, DOCX, TXT, Markdown, images and scanned PDFs (OCR), and arXiv papers
- **Chat experience:** a saved chat per document, follow-up questions, streaming replies, light and dark themes
- **Local or cloud model:** Ollama keeps data on your computer; Groq is used for deployment
- **Engineering:** automated tests, a repeatable accuracy check, user accounts, Docker

## Screenshots

| arXiv paper search |
|---|
| ![Searching arXiv](docs/arxiv.png) |

## Architecture

### 1. Adding a document

```mermaid
flowchart TD
    A["Upload a file or pick an arXiv paper"] --> B["Read the text<br/>(images and scans are read with OCR)"]
    B --> C["Split the text into overlapping chunks"]
    C --> D["Turn each chunk into an embedding"]
    D --> E[("Store in ChromaDB")]
```

### 2. Asking a question

```mermaid
flowchart TD
    Q["You ask a question"] --> K{"Already answered before?"}
    K -- Yes --> S["Show the saved answer"]
    K -- No --> H["Find the relevant text<br/>(meaning and keyword search)"]
    H --> F{"Anything relevant?"}
    F -- No --> N["Say it is not in your documents"]
    F -- Yes --> L["The model answers using only that text"]
    L --> R["Show the answer and save it in SQLite"]
```

### How each part works

1. **Chunking:** text is split into pieces of about 1,000 characters with a 150 character overlap.
2. **Embedding:** each piece is embedded once with `BAAI/bge-small-en-v1.5`; identical files are detected by hash.
3. **Retrieval:** vector and keyword rankings are merged, limited to the documents of the current chat.
4. **Generation:** the model receives only the retrieved excerpts. Detailed questions on short documents use the whole document.
5. **Citations:** the model's source numbers are removed from the text and returned by the API as sources.

## Accuracy

53 questions over three short sample documents and the paper *Attention Is All You Need*,
run with the local model:

| Measure | Result |
|---|---|
| Answerable questions answered correctly | 43 / 43 |
| Unanswerable questions refused | 9 / 10 |

This is a basic fact check on clean text, not a general benchmark. Details and the missed question:
[eval/REPORT.md](eval/REPORT.md).

## Problems solved along the way

| Problem | Fix |
|---|---|
| Answers were slow because the model wrote hidden "thinking" text first | Switched to the instruct version of the model |
| Vector search alone can miss exact names and codes | Added BM25 keyword ranking |
| OCR of a large image peaked near 900 MB, too much for a free server | Local OCR is switched off there and a Groq vision model reads images instead |
| The model left stray citation marks in answers | Citations are parsed and removed in code |

## Run it locally

Needs Python 3.13 and [Ollama](https://ollama.com). Commands are for Windows PowerShell.

```powershell
git clone https://github.com/Kaushikvarma22/RAG-chatbot.git
cd RAG-chatbot
ollama pull qwen3:4b-instruct
python -m venv $env:USERPROFILE\.venvs\rag-chatbot
& $env:USERPROFILE\.venvs\rag-chatbot\Scripts\python.exe -m pip install -r requirements.txt
.\run.bat
```

Then open `localhost:8000` in your browser (this works only on the computer running the app).
Interactive API documentation is at `/docs`.

### Settings

Optional, in a `.env` file (never committed):

| Name | Default | Meaning |
|---|---|---|
| `LLM_PROVIDER` | `ollama` | `ollama` or `groq` |
| `GROQ_API_KEY` | | Needed for Groq |
| `OLLAMA_MODEL` | `qwen3:4b-instruct` | Local model |
| `APP_PASSWORD` | | Asks for a password when set |
| `ENABLE_OCR` | `true` | Read images and scanned pages |

With Groq, the question and the matching parts of your documents are sent to Groq.

## Tests

```powershell
& $env:USERPROFILE\.venvs\rag-chatbot\Scripts\python.exe -m pytest
& $env:USERPROFILE\.venvs\rag-chatbot\Scripts\python.exe eval\run_eval.py
```

The tests replace the LLM with a stand-in, so they are fast and repeatable. The accuracy check uses
the real model and downloads the paper from arXiv.

## Deployment

`Dockerfile` and `render.yaml` are included. In Render choose **New → Blueprint**, pick the
repository and enter `GROQ_API_KEY` and `DATABASE_URL`. With `DEMO_MODE=true` (set in `render.yaml`) the site asks visitors to sign up or
log in. Each account keeps its own uploaded documents and chats, sample documents are shared,
and requests are rate limited. Online, images and scanned pages are read by a Groq vision
model, because the free server is too small to run OCR.

Accounts, documents and chats are kept in the Postgres database in `DATABASE_URL`, so they
survive the free server sleeping or restarting. Passwords are stored only as salted
PBKDF2 hashes. Without `DATABASE_URL`, a local SQLite file is used instead.

## Project structure

```
app/
  main.py        API endpoints, login and access checks
  documents.py   File reading and chunking
  ocr.py         Text from images and scans
  search.py      Embeddings, ChromaDB, hybrid search
  answer.py      RAG logic, prompts, citations
  llm.py         Ollama and Groq clients
  history.py     Chats and saved answers (SQLite)
  store.py       Accounts, saved documents and chats (Postgres or SQLite)
  arxiv.py       Paper search and download
  static/        Web interface
tests/           Automated tests
eval/            Sample documents, questions and report
docs/            Screenshots
```

## Limits and next ideas

- OCR reads text in pictures; it does not describe photos, and handwriting may be misread.
- Long documents are answered from the most relevant parts, so points can be missed.
- A small model can make mistakes: check important answers against the document.
- No password reset or email verification yet. Next: a re-ranking step.
