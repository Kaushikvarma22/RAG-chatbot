import time

from app import config, demo

import io
import json

from PIL import Image, ImageDraw, ImageFont

from app import answer, config, documents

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
    document_id = upload(client, "lease.txt", LEASE).json()["id"]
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
    demo.recent.clear()
    demo.load_samples()

    # No password needed, but nothing can be added or deleted.
    documents_list = client.get("/documents").json()
    assert len(documents_list) == 3
    assert client.post("/upload", files={"file": ("a.txt", b"hello")}).status_code == 403
    assert client.delete("/documents/" + documents_list[0]["id"]).status_code == 403
    assert client.get("/arxiv?query=rag").status_code == 403

    # Each browser sees only its own chat.
    client.post("/chats/all/ask", json={"question": "gym fee?", "document_ids": [documents_list[0]["id"]]})
    assert len(client.get("/chats/all/messages").json()) == 2
    client.cookies.clear()
    assert client.get("/chats/all/messages").json() == []

    # Too many questions are refused.
    demo.recent.extend([time.time()] * demo.PER_MINUTE)
    assert client.post("/ask", json={"question": "x", "document_ids": ["x"]}).status_code == 429
    demo.recent.clear()
