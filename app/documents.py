"""Reads uploaded files, splits them into chunks and saves them."""
import hashlib
import io
import json
from pathlib import Path

from docx import Document
from pypdf import PdfReader

from app import config

DATA_DIR = config.PROJECT_DIR / "data" / "documents"

IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
ALLOWED_TYPES = {".pdf", ".docx", ".txt", ".md"} | IMAGE_TYPES
MAX_OCR_PAGES = 30  # reading scanned pages is slow
MAX_DOCUMENTS = 10
MAX_BYTES = 10 * 1024 * 1024  # 10 MB
MAX_PAGES = 100
CHUNK_SIZE = 1000  # characters in one chunk
OVERLAP = 150      # characters repeated between neighbouring chunks


def image_reader():
    """OCR on this computer if allowed, otherwise Groq if it is in use."""
    if config.ENABLE_OCR:
        from app import ocr  # loaded only when needed, to save memory
        return ocr
    if config.LLM_PROVIDER == "groq" and config.GROQ_API_KEY:
        from app import vision
        return vision
    return None


def extract_pages(filename, data):
    """Returns the text of each page. Only PDFs have real page numbers."""
    suffix = Path(filename).suffix.lower()
    if suffix == ".pdf":
        reader = PdfReader(io.BytesIO(data))
        if len(reader.pages) > MAX_PAGES:
            raise ValueError(f"The PDF has more than {MAX_PAGES} pages.")
        pages = [page.extract_text() or "" for page in reader.pages]
        # Pages with almost no text are probably scans, so read them with OCR.
        scanned = [number for number, text in enumerate(pages) if len(text.strip()) < 20]
        reader_module = image_reader() if scanned else None
        if reader_module:
            if len(scanned) > MAX_OCR_PAGES:
                raise ValueError(f"The PDF has more than {MAX_OCR_PAGES} scanned pages.")
            for number, text in reader_module.read_pdf_pages(data, scanned).items():
                pages[number] = max(pages[number], text, key=len)
        return pages
    if suffix in IMAGE_TYPES:
        reader_module = image_reader()
        if not reader_module:
            raise ValueError("Image reading is switched off on this server.")
        return [reader_module.read_image(data)]
    if suffix == ".docx":
        doc = Document(io.BytesIO(data))
        lines = [p.text for p in doc.paragraphs]
        for table in doc.tables:
            for row in table.rows:
                lines.append(" | ".join(cell.text for cell in row.cells))
        return ["\n".join(lines)]
    return [data.decode("utf-8-sig", errors="replace")]


def split_text(text, size=CHUNK_SIZE, overlap=OVERLAP):
    """Cuts text into overlapping pieces without breaking words."""
    words = text.split()
    chunks = []
    current = []
    length = 0
    for word in words:
        if current and length + len(word) + 1 > size:
            chunks.append(" ".join(current))
            # Start the next chunk with the last few words of this one.
            tail = []
            tail_length = 0
            for previous in reversed(current):
                if tail_length + len(previous) + 1 > overlap:
                    break
                tail.insert(0, previous)
                tail_length += len(previous) + 1
            current = tail
            length = tail_length
        current.append(word)
        length += len(word) + 1
    if current:
        chunks.append(" ".join(current))
    return chunks


def file_path(document_id, filename):
    return DATA_DIR / "files" / (document_id + Path(filename).suffix.lower())


def join_chunks(chunks):
    """Rebuilds the text of each page, for documents saved without it."""
    pages = {}
    previous = {}  # the chunk before, on the same page
    for chunk in chunks:
        words = chunk["text"].split()
        # split_text starts a chunk with the last words of the one before,
        # up to OVERLAP characters. Count them the same way and skip them.
        repeated = length = 0
        for word in reversed(previous.get(chunk["page"], [])):
            if length + len(word) + 1 > OVERLAP:
                break
            repeated += 1
            length += len(word) + 1
        pages.setdefault(chunk["page"], []).extend(words[repeated:])
        previous[chunk["page"]] = words
    return [" ".join(pages.get(number, [])) for number in range(1, max(pages, default=0) + 1)]


def list_documents():
    """Returns every saved document, without its chunks."""
    documents = []
    for path in sorted(DATA_DIR.glob("*.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        record.pop("pages", None)
        record["chunk_count"] = len(record.pop("chunks"))
        documents.append(record)
    return documents


def add_document(filename, data, owner=None):
    """Checks a file, splits it into chunks and saves it."""
    if Path(filename).suffix.lower() not in ALLOWED_TYPES:
        raise ValueError("Only PDF, DOCX, TXT, MD and image files are supported.")
    if len(data) > MAX_BYTES:
        raise ValueError("The file is larger than 10 MB.")

    # A hash is a fingerprint: the same file always gives the same value.
    # In the public demo the owner is mixed in, so visitors never share an upload.
    document_id = hashlib.sha256((owner or "").encode() + data).hexdigest()[:12]
    path = DATA_DIR / f"{document_id}.json"
    if path.exists():
        record = json.loads(path.read_text(encoding="utf-8"))
        return {
            "id": document_id,
            "name": record["name"],
            "chunk_count": len(record["chunks"]),
            "duplicate": True,
        }

    if sum(doc.get("owner") == owner for doc in list_documents()) >= MAX_DOCUMENTS:
        raise ValueError(f"You already have {MAX_DOCUMENTS} documents. Delete one first.")

    try:
        pages = extract_pages(filename, data)
    except ValueError:
        raise
    except Exception:
        raise ValueError("Could not read the file. It may be damaged or password-protected.")

    chunks = []
    for page_number, page_text in enumerate(pages, start=1):
        for text in split_text(page_text):
            chunks.append({"page": page_number, "text": text})
    if not chunks:
        raise ValueError("No readable text found in this file.")

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    # The full text and the original file are kept, so the document can be opened.
    original = file_path(document_id, filename)
    original.parent.mkdir(exist_ok=True)
    original.write_bytes(data)
    record = {"id": document_id, "name": filename, "chunks": chunks, "pages": pages}
    if owner:
        record["owner"] = owner
    path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    return {"id": document_id, "name": filename, "chunk_count": len(chunks), "duplicate": False}


def get_document(document_id):
    """Returns one document with its chunks, or None if it does not exist."""
    # Compare with real file names, so an odd id cannot reach other files.
    for path in DATA_DIR.glob("*.json"):
        if path.stem == document_id:
            return json.loads(path.read_text(encoding="utf-8"))
    return None


def delete_document(document_id):
    record = get_document(document_id)
    if record is None:
        return False
    file_path(document_id, record["name"]).unlink(missing_ok=True)
    (DATA_DIR / f"{document_id}.json").unlink()
    return True
