"""Reads images and scanned pages with Groq, for servers too small to run OCR."""
import io

import pypdfium2
from PIL import Image, ImageOps

from app import llm

MAX_PAGES = 5  # each page is one request to Groq


def read_image(data):
    with Image.open(io.BytesIO(data)) as picture:
        upright = ImageOps.exif_transpose(picture).convert("RGB")
    return _read(upright)


def read_pdf_pages(data, page_numbers):
    """Returns {page number: text} for the given pages (counting from 0)."""
    if len(page_numbers) > MAX_PAGES:
        raise ValueError(f"Online, at most {MAX_PAGES} scanned pages can be read.")
    pdf = pypdfium2.PdfDocument(data)
    try:
        return {n: _read(pdf[n].render(scale=2).to_pil()) for n in page_numbers}
    finally:
        pdf.close()


def _read(picture):
    try:
        return llm.read_image_with_groq(picture)
    except llm.LLMError as error:
        raise ValueError(str(error))
