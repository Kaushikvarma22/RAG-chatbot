import time
from datetime import date, timedelta

from app import config, demo

import io
import json

from PIL import Image, ImageDraw, ImageFont

from app import answer, config, documents, store

LEASE = b"The monthly rent is 15000 rupees. The tenant must give two months notice. Pets are not allowed."


def upload(client, name, data):
    return client.post("/upload", files={"file": (name, data)})


def ask(client, chat_id, question):
    """Asks in a chat and returns the final event."""
    response = client.post(f"/chats/{chat_id}/ask", json={"question": question})
    return json.loads(response.text.strip().split("\n")[-1])


def picture(text):
    image = Image.new("RGB", (900, 200), "white")
    if text:
        ImageDraw.Draw(image).text((30, 70), text, fill="black", font=ImageFont.load_default(40))
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def test_password_protects_the_app(client, monkeypatch):
    monkeypatch.setattr(config, "APP_PASSWORD", "open-sesame")
    assert client.get("/documents").status_code == 401
    assert client.get("/documents", auth=("me", "wrong")).status_code == 401
    assert client.get("/documents", auth=("me", "open-sesame")).status_code == 200
    assert client.get("/health").status_code == 200


def test_server_without_password_stays_closed(client, monkeypatch):
    monkeypatch.setattr(config, "ON_SERVER", True)
    monkeypatch.setattr(config, "APP_PASSWORD", "")
    assert client.get("/documents").status_code == 503


def test_images_are_refused_when_ocr_is_off(client, monkeypatch):
    monkeypatch.setattr(config, "ENABLE_OCR", False)
    assert upload(client, "a.png", picture("hello")).status_code == 400


def test_chunks_overlap_and_keep_words_whole():
    text = " ".join(f"word{n}" for n in range(500))
    chunks = documents.split_text(text, size=200, overlap=40)
    assert all(len(chunk) <= 200 for chunk in chunks)
    assert chunks[1].split()[0] in chunks[0].split()
    assert {w for c in chunks for w in c.split()} == set(text.split())


def test_same_file_is_not_saved_twice(client):
    first = upload(client, "a.txt", LEASE).json()
    second = upload(client, "copy.txt", LEASE).json()
    assert second["duplicate"] and second["id"] == first["id"]


def test_bad_files_are_rejected(client):
    assert upload(client, "a.exe", b"x").status_code == 400
    assert upload(client, "a.pdf", b"not a pdf").status_code == 400
    assert upload(client, "blank.png", picture("")).status_code == 400


def test_document_limit(client):
    for n in range(documents.MAX_DOCUMENTS):
        assert upload(client, f"{n}.txt", f"file number {n}".encode()).status_code == 200
    assert upload(client, "extra.txt", b"one too many").status_code == 400


def test_text_is_read_from_an_image(client):
    document_id = upload(client, "bill.png", picture("Total amount 4500 rupees")).json()["id"]
    chunks = client.get(f"/documents/{document_id}/chunks").json()
    assert "4500" in chunks[0]["text"]


def test_answer_has_sources_and_is_saved(client, fake_llm):
    document_id = upload(client, "lease.txt", LEASE).json()["id"]
    first = ask(client, document_id, "How much is the rent?")
    assert first["answer"] == "The rent is 15000 rupees."
    assert first["sources"][0]["name"] == "lease.txt"

    again = ask(client, document_id, "How much is the rent?")
    assert again["cached"] and fake_llm.calls == 1
    assert len(client.get(f"/chats/{document_id}/messages").json()) == 4


def test_unrelated_question_does_not_reach_the_llm(client, fake_llm):
    document_id = upload(client, "lease.txt", LEASE).json()["id"]
    event = ask(client, document_id, "What is the capital of France?")
    assert event["answer"] == answer.NOT_FOUND
    assert fake_llm.calls == 0


def test_source_numbers_are_removed_cleanly(client, fake_llm):
    fake_llm.reply = "Rent is 15000 rupees.\n\n[1] and [2]"
    # Two passages, so both numbers are real citations.
    document_id = upload(client, "lease.txt", LEASE + b" The deposit is one month of rent." * 40).json()["id"]
    assert len(client.get(f"/documents/{document_id}/chunks").json()) >= 2
    assert ask(client, document_id, "How much is the rent?")["answer"] == "Rent is 15000 rupees."


def test_each_document_has_its_own_chat(client):
    lease = upload(client, "lease.txt", LEASE).json()["id"]
    other = upload(client, "other.txt", b"The library closes at 8 pm.").json()["id"]
    ask(client, lease, "How much is the rent?")
    assert client.get(f"/chats/{other}/messages").json() == []

    client.delete(f"/documents/{lease}")
    assert client.get(f"/chats/{lease}/messages").status_code == 404


def test_public_demo(client, monkeypatch):
    monkeypatch.setattr(config, "DEMO_MODE", True)
    monkeypatch.setattr(config, "APP_PASSWORD", "secret")
    demo.clear_limits()
    demo.load_samples()
    assert client.get("/documents").status_code == 401  # log in first
    assert client.post("/signup", json={"username": "asha", "password": "short"}).status_code == 400
    assert client.post("/signup", json={"username": "asha", "password": "library123"}).status_code == 200
    assert client.post("/signup", json={"username": "ASHA", "password": "library123"}).status_code == 409
    sample = client.get("/documents").json()[0]["id"]

    # A visitor can upload, and sees that file next to the samples.
    mine = client.post("/upload", files={"file": ("a.txt", b"The code is 42.")}).json()["id"]
    assert len(client.get("/documents").json()) == 4
    assert client.delete("/documents/" + sample).status_code == 403
    client.post(f"/chats/{mine}/ask", json={"question": "code?"})
    assert len(client.get(f"/chats/{mine}/messages").json()) == 2

    # Logging in again brings back the same documents and chat.
    client.post("/logout")
    assert client.get("/documents").status_code == 401
    assert client.post("/login", json={"username": "asha", "password": "wrong-password"}).status_code == 401
    assert client.post("/login", json={"username": "asha", "password": "library123"}).status_code == 200
    assert len(client.get("/documents").json()) == 4
    assert len(client.get(f"/chats/{mine}/messages").json()) == 2

    # Another account cannot see, read, ask about or delete it.
    client.cookies.clear()
    client.post("/signup", json={"username": "ravi", "password": "library123"})
    assert len(client.get("/documents").json()) == 3
    assert client.get(f"/documents/{mine}/chunks").status_code == 404
    assert client.get(f"/chats/{mine}/messages").status_code == 404
    assert client.post("/ask", json={"question": "code?", "document_ids": [mine]}).status_code == 404
    assert client.delete("/documents/" + mine).status_code == 404

    # Too many questions are refused.
    # Rejected requests do not count, and one visitor's limit does not block another.
    for n in range(12):
        assert client.post("/ask", json={"question": "", "document_ids": [sample]}).status_code == 422
    for n in range(10):
        assert client.post("/ask", json={"question": f"fee {n}?", "document_ids": [sample]}).status_code == 200
    assert client.post("/ask", json={"question": "fee?", "document_ids": [sample]}).status_code == 429
    client.cookies.clear()
    client.post("/login", json={"username": "asha", "password": "library123"})
    assert client.post("/ask", json={"question": "fee?", "document_ids": [sample]}).status_code == 200
    demo.clear_limits()


def test_static_files_skip_the_session_lookup(client, monkeypatch):
    monkeypatch.setattr(config, "DEMO_MODE", True)
    demo.clear_limits()
    assert client.post("/signup", json={"username": "asha", "password": "library123"}).status_code == 200
    calls = []
    real = store.session_user

    def counted(token):
        calls.append(token)
        return real(token)

    monkeypatch.setattr(store, "session_user", counted)
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/").status_code == 200
    assert calls == []
    assert client.get("/documents").status_code == 200
    assert len(calls) == 1


def test_open_document(client):
    text = "First line.\n" + "word " * 600 + "\nLast line."
    added = client.post("/upload", files={"file": ("notes.txt", text.encode())}).json()["id"]
    content = client.get(f"/documents/{added}/content").json()
    assert content["pages"] == [text] and content["kind"] == "text"
    assert client.get(f"/documents/{added}/file").status_code == 404  # text is not sent as a file

    # Older documents are rebuilt from their chunks without repeating words.
    record = documents.get_document(added)
    assert documents.join_chunks(record["chunks"])[0].split() == text.split()
    client.delete(f"/documents/{added}")
    assert not documents.file_path(added, "notes.txt").exists()


def test_brackets_that_are_not_citations_stay(client, fake_llm):
    fake_llm.reply = "The handbook lists the code as [2027]. [1]"
    document_id = upload(client, "lease.txt", LEASE).json()["id"]
    assert ask(client, document_id, "What is the code?")["answer"] == "The handbook lists the code as [2027]."
    fake_llm.reply = "The code is 42【1】."
    assert ask(client, document_id, "What code is listed?")["answer"] == "The code is 42."


def test_facts_win_over_a_not_found_sentence(client, fake_llm):
    fake_llm.reply = ("The rent is 15000 rupees and the tenant must give two months notice before leaving. "
                      "Pets are not allowed in the building at any time. [1] "
                      "No related information found in your documents.")
    document_id = upload(client, "lease.txt", LEASE).json()["id"]
    reply = ask(client, document_id, "What are the lease terms?")["answer"]
    assert "15000" in reply and "No related information" not in reply


def test_full_questions_are_not_follow_ups():
    previous = ("What is the late fine?", "5 rupees.")
    assert not answer.is_follow_up("Is it possible to renew a library book online?", previous)
    assert answer.is_follow_up("Can I renew it?", previous)
    assert answer.is_follow_up("explain that more", previous)
    assert answer.is_follow_up("why?", previous)


def test_saved_answers_expire_when_the_date_changes(client, fake_llm, monkeypatch):
    document_id = upload(client, "lease.txt", LEASE).json()["id"]
    ask(client, document_id, "How much is the rent?")
    assert ask(client, document_id, "How much is the rent?")["cached"]

    class Tomorrow(date):
        @classmethod
        def today(cls):
            return date.today() + timedelta(days=1)

    monkeypatch.setattr(answer, "date", Tomorrow)
    assert not ask(client, document_id, "How much is the rent?")["cached"]


def test_accounts_survive_a_restart(client, monkeypatch):
    monkeypatch.setattr(config, "DEMO_MODE", True)
    client.post("/signup", json={"username": "asha", "password": "library123"})
    mine = client.post("/upload", files={"file": ("a.txt", b"The code is 42.")}).json()["id"]

    # A restart empties the server's disk; the database keeps the documents.
    for path in documents.DATA_DIR.glob("*"):
        if path.is_file():
            path.unlink()
    documents.file_path(mine, "a.txt").unlink()
    demo.restore_accounts()
    assert [d["name"] for d in client.get("/documents").json()] == ["a.txt"]
    assert client.get(f"/documents/{mine}/file").status_code == 404  # text files are shown as text
    assert client.get(f"/documents/{mine}/content").json()["pages"] == ["The code is 42."]

