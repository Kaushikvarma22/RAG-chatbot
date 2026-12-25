"""OCR: reads the text inside pictures and scanned PDF pages, on this laptop."""
import io
import threading
from functools import lru_cache

import pypdfium2
from PIL import Image, ImageOps
from rapidocr import RapidOCR

MAX_SIDE = 2000  # very large pictures are shrunk, to save time and memory
# The PDF library cannot handle two files at once, so take turns.
LOCK = threading.Lock()


@lru_cache
def get_engine():
    return RapidOCR()


def _read(image):
    image.thumbnail((MAX_SIDE, MAX_SIDE))
    result = get_engine()(image)
    return "\n".join(result.txts or [])


def read_image(data):
    with Image.open(io.BytesIO(data)) as picture:
        # Phone photos are often stored sideways; turn them the right way up.
        upright = ImageOps.exif_transpose(picture).convert("RGB")
    with LOCK:
        return _read(upright)


def read_pdf_pages(data, page_numbers):
    """Returns {page number: text} for the given pages (counting from 0)."""
    with LOCK:
        pdf = pypdfium2.PdfDocument(data)
        try:
            return {n: _read(pdf[n].render(scale=2).to_pil()) for n in page_numbers}
        finally:
            pdf.close()
