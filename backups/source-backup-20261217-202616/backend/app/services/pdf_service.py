"""PDF upload extraction service using PyMuPDF."""

import hashlib
from pathlib import Path
from typing import BinaryIO

import fitz


def sha256_stream(stream: BinaryIO) -> str:
    digest = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(chunk)
    stream.seek(0)
    return digest.hexdigest()


def extract_pdf_pages(path: Path) -> list[dict]:
    pages: list[dict] = []
    with fitz.open(path) as pdf:
        for index, page in enumerate(pdf, start=1):
            pages.append({"page_number": index, "text": page.get_text("text")})
    return pages
