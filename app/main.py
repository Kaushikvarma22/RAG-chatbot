"""The backend. Every address (endpoint) of the app starts here."""
import base64
import json
import secrets
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import answer, arxiv, config, demo, documents, history, llm, search

STATIC_DIR = config.PROJECT_DIR / "app" / "static"


def warm_up():
    search.get_model()
    llm.warm_up()


@asynccontextmanager
async def lifespan(app):
    if config.DEMO_MODE:
        demo.load_samples()
    # Load the models in the background while the app starts.
    threading.Thread(target=warm_up, daemon=True).start()
    yield


app = FastAPI(title="RAG Chatbot", lifespan=lifespan)


def password_ok(header):
    """Checks the "Basic" sign-in the browser sends. Any user name is accepted."""
    try:
        kind, encoded = header.split(" ", 1)
        password = base64.b64decode(encoded).split(b":", 1)[1]
    except (ValueError, IndexError):
        return False
    # compare_digest takes the same time for any guess, so timing reveals nothing.
    return kind.lower() == "basic" and secrets.compare_digest(password, config.APP_PASSWORD.encode())


async def run_demo(request, call_next):
    """The rules for visitors of the public demo."""
    method, path = request.method, request.url.path
    if demo.is_blocked(method, path):
        return JSONResponse({"detail": "This is switched off in the public demo."}, status_code=403)
    if demo.is_question(method, path) and demo.over_limit():
        return JSONResponse(
            {"detail": "The demo is busy. Please try again in a minute or later."}, status_code=429)
    request.state.visitor = demo.visitor_id(request.cookies.get("visitor"))
    response = await call_next(request)
    response.set_cookie("visitor", request.state.visitor, max_age=86400, httponly=True, samesite="lax")
    return response


@app.middleware("http")
async def require_password(request, call_next):
    """Runs before every request. "/health" stays open so the server can be checked."""
    if request.url.path != "/health":
        if config.DEMO_MODE:
            return await run_demo(request, call_next)
        if config.ON_SERVER and not config.APP_PASSWORD:
            return PlainTextResponse("Set APP_PASSWORD on the server first.", status_code=503)
        if config.APP_PASSWORD and not password_ok(request.headers.get("authorization", "")):
            return PlainTextResponse(
                "Password needed.", status_code=401,
                headers={"WWW-Authenticate": 'Basic realm="DocChat"'},
            )
    return await call_next(request)
# Lets the browser download the page's style and script files.
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


# "@app.get('/')" means: when someone visits "/", run the function below.
@app.get("/")
def home():
    """The chat screen."""
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
def health():
    """Shows that the app is alive and which model it will use."""
    if config.LLM_PROVIDER == "groq":
        model = config.GROQ_MODEL
    else:
        model = config.OLLAMA_MODEL
    # Never return the API key here: anyone who opens this page can read it.
    return {"status": "ok", "llm_provider": config.LLM_PROVIDER, "model": model, "demo": config.DEMO_MODE}


# "post" means the visitor is sending something to the app, here a file.
@app.post("/upload")
def upload(file: UploadFile):
    # Read at most one byte over the limit, enough to know the file is too big.
    data = file.file.read(documents.MAX_BYTES + 1)
    return save_document(file.filename, data)


def save_document(filename, data):
    try:
        result = documents.add_document(filename, data)
    except ValueError as error:
        # 400 means "there is a problem with what you sent".
        raise HTTPException(status_code=400, detail=str(error))
    search.index_document(result["id"])
    history.clear_cache()  # saved answers may be out of date now
    return result


@app.get("/arxiv")
def find_papers(query: str = Query(min_length=2, max_length=200)):
    try:
        return arxiv.search_papers(query)
    except arxiv.ArxivError as error:
        raise HTTPException(status_code=502, detail=str(error))


class Paper(BaseModel):
    id: str = Field(max_length=40)
    title: str = Field(min_length=1, max_length=500)


@app.post("/arxiv/add")
def add_paper(paper: Paper):
    """Downloads a paper and adds it like an uploaded file."""
    try:
        data = arxiv.download_pdf(paper.id)
    except arxiv.ArxivError as error:
        raise HTTPException(status_code=502, detail=str(error))
    # Remove characters that are not allowed in file names.
    name = " ".join("".join(c for c in paper.title if c not in '\\/:*?"<>|').split())[:100]
    return save_document(f"{name}.pdf", data)


@app.get("/search")
def find(question: str = Query(min_length=1), document_ids: list[str] = Query()):
    """Finds the chunks that best match a question, in the chosen documents."""
    check_documents(document_ids)
    return search.search(question, document_ids)


def check_documents(document_ids):
    for document_id in document_ids:
        if documents.get_document(document_id) is None:
            raise HTTPException(status_code=404, detail=f"Document not found: {document_id}")


# This describes what "/ask" expects to receive.
class Question(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    document_ids: list[str] = Field(min_length=1, max_length=documents.MAX_DOCUMENTS)


@app.post("/ask")
def ask(body: Question):
    """Answers a question using only the chosen documents."""
    check_documents(body.document_ids)
    try:
        return answer.answer_question(body.question, body.document_ids)
    except llm.LLMError as error:
        # 503 means "a service this app needs is not available right now".
        raise HTTPException(status_code=503, detail=str(error))


@app.get("/documents")
def show_documents():
    return documents.list_documents()


@app.get("/documents/{document_id}/chunks")
def show_chunks(document_id: str):
    """Lets you see how a document was split."""
    record = documents.get_document(document_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    return record["chunks"]


@app.delete("/documents/{document_id}")
def remove_document(document_id: str):
    if not documents.delete_document(document_id):
        raise HTTPException(status_code=404, detail="Document not found.")
    search.remove_document(document_id)
    history.clear_chat(document_id)
    history.clear_cache()
    return {"deleted": document_id}


def history_key(request, chat_id):
    """In the demo, every visitor gets private chats."""
    return f"{request.state.visitor}:{chat_id}" if config.DEMO_MODE else chat_id


# Each document has its own chat, named by its id. "all" is the shared chat.
def check_chat(chat_id):
    if chat_id != "all":
        check_documents([chat_id])


@app.get("/chats/{chat_id}/messages")
def show_messages(chat_id: str, request: Request):
    check_chat(chat_id)
    return history.get_messages(history_key(request, chat_id))


@app.delete("/chats/{chat_id}/messages")
def clear_messages(chat_id: str, request: Request):
    check_chat(chat_id)
    history.clear_chat(history_key(request, chat_id))
    if not config.DEMO_MODE:  # visitors should not wipe the shared saved answers
        history.clear_cache()
    return {"cleared": chat_id}


class ChatQuestion(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    document_ids: list[str] = Field(default=[], max_length=documents.MAX_DOCUMENTS)


@app.post("/chats/{chat_id}/ask")
def chat(chat_id: str, body: ChatQuestion, request: Request):
    """Answers inside a chat, sending the reply piece by piece."""
    check_chat(chat_id)
    # A document's chat only ever searches that document.
    ids = body.document_ids if chat_id == "all" else [chat_id]
    if not ids:
        raise HTTPException(status_code=400, detail="Choose at least one document.")
    check_documents(ids)
    key = history_key(request, chat_id)
    messages = history.get_messages(key)
    previous = (messages[-2]["text"], messages[-1]["text"]) if len(messages) >= 2 else None

    def events():
        try:
            for event in answer.stream_answer(body.question, ids, previous):
                if event["type"] == "done":
                    history.add_exchange(key, body.question, event["answer"], event["sources"])
                yield json.dumps(event) + "\n"
        except llm.LLMError as error:
            yield json.dumps({"type": "error", "detail": str(error)}) + "\n"

    # One JSON object per line.
    return StreamingResponse(events(), media_type="application/x-ndjson")
