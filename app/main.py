"""The backend. Every address (endpoint) of the app starts here."""
import asyncio
import base64
import json
import secrets
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import answer, arxiv, config, demo, documents, history, llm, search, store

STATIC_DIR = config.PROJECT_DIR / "app" / "static"


def warm_up():
    search.get_model()
    llm.warm_up()


@asynccontextmanager
async def lifespan(app):
    if config.DEMO_MODE:
        store.setup()
        demo.load_samples()
        demo.restore_accounts()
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


OPEN_PATHS = {"/", "/health", "/login", "/signup"}  # usable before logging in


async def run_demo(request, call_next):
    """The rules for visitors of the public demo."""
    method, path = request.method, request.url.path
    # The page, its files, and login do not need a database lookup.
    needs_user = path not in OPEN_PATHS and not path.startswith("/static/")
    user = await asyncio.to_thread(store.session_user, request.cookies.get("session")) if needs_user else None
    if not user and path not in OPEN_PATHS and not path.startswith("/static/"):
        return JSONResponse({"detail": "Please log in."}, status_code=401)
    request.state.user = user
    kind = demo.kind_of(method, path)
    # Limits count per account; before login, per browser.
    visitor = request.state.visitor = user[0] if user else demo.visitor_id(request.cookies.get("visitor"))
    if kind and demo.over_limit(kind, visitor):
        return JSONResponse(
            {"detail": "The demo is busy. Please try again in a minute or later."}, status_code=429)
    response = await call_next(request)
    # Only requests the app accepted count towards the limit.
    if kind and response.status_code < 400:
        demo.record(kind, visitor)
    response.set_cookie("visitor", request.state.visitor, max_age=86400, httponly=True, samesite="lax")
    return response


@app.middleware("http")
async def check_for_updates(request, call_next):
    """Tells browsers to ask for a newer page before reusing a saved copy."""
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-cache"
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


# ---------- Accounts (public demo) ----------

class Credentials(BaseModel):
    username: str = Field(max_length=30)
    password: str = Field(max_length=200)


def signed_in(user_id, username):
    response = JSONResponse({"username": username})
    response.set_cookie("session", store.start_session(user_id), max_age=store.SESSION_DAYS * 86400,
                        httponly=True, secure=config.ON_SERVER, samesite="lax")
    return response


@app.post("/signup")
def signup(body: Credentials):
    try:
        user_id = store.create_user(body.username.strip(), body.password)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))
    if user_id is None:
        raise HTTPException(status_code=409, detail="That username is taken. Try another.")
    return signed_in(user_id, body.username.strip().lower())


@app.post("/login")
def login(body: Credentials):
    user_id = store.check_login(body.username.strip(), body.password)
    if user_id is None:
        raise HTTPException(status_code=401, detail="Wrong username or password.")
    return signed_in(user_id, body.username.strip().lower())


@app.post("/logout")
def logout(request: Request):
    store.end_session(request.cookies.get("session"))
    response = JSONResponse({"ok": True})
    response.delete_cookie("session")
    return response


@app.get("/me")
def me(request: Request):
    if not config.DEMO_MODE:
        return {"username": None}
    return {"username": request.state.user[1]}


# "post" means the visitor is sending something to the app, here a file.
@app.post("/upload")
def upload(file: UploadFile, request: Request):
    # Read at most one byte over the limit, enough to know the file is too big.
    data = file.file.read(documents.MAX_BYTES + 1)
    return save_document(file.filename, data, request)


def owner_of(request):
    """In the demo, uploads belong to the visitor. Otherwise nobody owns them."""
    return request.state.user[0] if config.DEMO_MODE else None


def save_document(filename, data, request):
    if config.DEMO_MODE and store.count_documents() >= demo.MAX_SAVED:
        raise HTTPException(status_code=503, detail="The demo storage is full. Please try later.")
    try:
        result = documents.add_document(filename, data, owner_of(request))
    except ValueError as error:
        # 400 means "there is a problem with what you sent".
        raise HTTPException(status_code=400, detail=str(error))
    search.index_document(result["id"])
    if config.DEMO_MODE and not result["duplicate"]:
        store.save_document(documents.get_document(result["id"]), data)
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
def add_paper(paper: Paper, request: Request):
    """Downloads a paper and adds it like an uploaded file."""
    try:
        data = arxiv.download_pdf(paper.id)
    except arxiv.ArxivError as error:
        raise HTTPException(status_code=502, detail=str(error))
    # Remove characters that are not allowed in file names.
    name = " ".join("".join(c for c in paper.title if c not in '\\/:*?"<>|').split())[:100]
    return save_document(f"{name}.pdf", data, request)


@app.get("/search")
def find(request: Request, question: str = Query(min_length=1), document_ids: list[str] = Query()):
    """Finds the chunks that best match a question, in the chosen documents."""
    check_documents(document_ids, request)
    return search.search(question, document_ids)


def can_see(record, request):
    """Sample files are for everyone; an upload only for the visitor who made it."""
    return not config.DEMO_MODE or record.get("owner") in (None, request.state.user[0])


def check_documents(document_ids, request):
    for document_id in document_ids:
        record = documents.get_document(document_id)
        if record is None or not can_see(record, request):
            raise HTTPException(status_code=404, detail=f"Document not found: {document_id}")


# This describes what "/ask" expects to receive.
class Question(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    document_ids: list[str] = Field(min_length=1, max_length=documents.MAX_DOCUMENTS)


@app.post("/ask")
def ask(body: Question, request: Request):
    """Answers a question using only the chosen documents."""
    check_documents(body.document_ids, request)
    try:
        return answer.answer_question(body.question, body.document_ids)
    except llm.LLMError as error:
        # 503 means "a service this app needs is not available right now".
        raise HTTPException(status_code=503, detail=str(error))


@app.get("/documents")
def show_documents(request: Request):
    visible = [doc for doc in documents.list_documents() if can_see(doc, request)]
    for doc in visible:
        owner = doc.pop("owner", None)  # never send visitor names to the browser
        doc["mine"] = not config.DEMO_MODE or owner is not None
    return visible


@app.get("/documents/{document_id}/chunks")
def show_chunks(document_id: str, request: Request):
    """Lets you see how a document was split."""
    check_documents([document_id], request)
    return documents.get_document(document_id)["chunks"]


# Only these are sent to the browser as files; other types are shown as text.
VIEWABLE = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg", ".webp": "image/webp", ".bmp": "image/bmp"}


@app.get("/documents/{document_id}/content")
def show_content(document_id: str, request: Request):
    """Everything needed to open a document on screen."""
    check_documents([document_id], request)
    record = documents.get_document(document_id)
    suffix = Path(record["name"]).suffix.lower()
    has_file = suffix in VIEWABLE and documents.file_path(document_id, record["name"]).exists()
    return {
        "name": record["name"],
        "kind": "pdf" if suffix == ".pdf" else "image" if suffix in VIEWABLE else "text",
        "has_file": has_file,
        "pages": record.get("pages") or documents.join_chunks(record["chunks"]),
    }


@app.get("/documents/{document_id}/file")
def show_file(document_id: str, request: Request):
    """The original PDF or image."""
    check_documents([document_id], request)
    name = documents.get_document(document_id)["name"]
    suffix = Path(name).suffix.lower()
    path = documents.file_path(document_id, name)
    if suffix not in VIEWABLE or not path.exists():
        raise HTTPException(status_code=404, detail="The original file is not available.")
    return FileResponse(path, media_type=VIEWABLE[suffix], filename=name,
                        content_disposition_type="inline", headers={"X-Content-Type-Options": "nosniff"})


@app.delete("/documents/{document_id}")
def remove_document(document_id: str, request: Request):
    check_documents([document_id], request)
    if config.DEMO_MODE and not documents.get_document(document_id).get("owner"):
        raise HTTPException(status_code=403, detail="Sample documents cannot be deleted.")
    documents.delete_document(document_id)
    search.remove_document(document_id)
    if config.DEMO_MODE:
        store.delete_document(document_id)
    history.clear_chat(history_key(request, document_id))
    history.clear_cache()
    return {"deleted": document_id}


def history_key(request, chat_id):
    """In the demo, every visitor gets private chats."""
    return f"{request.state.user[0]}:{chat_id}" if config.DEMO_MODE else chat_id


# Each document has its own chat, named by its id. "all" is the shared chat.
def check_chat(chat_id, request):
    if chat_id != "all":
        check_documents([chat_id], request)


@app.get("/chats/{chat_id}/messages")
def show_messages(chat_id: str, request: Request):
    check_chat(chat_id, request)
    return history.get_messages(history_key(request, chat_id))


@app.delete("/chats/{chat_id}/messages")
def clear_messages(chat_id: str, request: Request):
    check_chat(chat_id, request)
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
    check_chat(chat_id, request)
    # A document's chat only ever searches that document.
    ids = body.document_ids if chat_id == "all" else [chat_id]
    if not ids:
        raise HTTPException(status_code=400, detail="Choose at least one document.")
    check_documents(ids, request)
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
