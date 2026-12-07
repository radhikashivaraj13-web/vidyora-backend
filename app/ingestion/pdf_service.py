from dataclasses import dataclass
import hashlib
from pathlib import Path
from typing import BinaryIO
from uuid import uuid4

import pymupdf
from fastapi import UploadFile

UPLOAD_DIRECTORY = Path(__file__).resolve().parents[2] / "uploads"
MAX_UPLOAD_SIZE = 10 * 1024 * 1024
READ_CHUNK_SIZE = 64 * 1024


@dataclass(frozen=True)
class ProcessedPDF:
    path: Path
    page_texts: tuple[str, ...]
    sha256: str
    character_count: int


class UploadTooLargeError(Exception):
    pass


class InvalidPDFError(Exception):
    pass


class EmptyPDFError(Exception):
    pass


class ScannedPDFError(Exception):
    pass


class PDFExtractionError(Exception):
    pass


def _create_unique_upload_file() -> tuple[Path, BinaryIO]:
    UPLOAD_DIRECTORY.mkdir(parents=True, exist_ok=True)

    for _ in range(5):
        destination = UPLOAD_DIRECTORY / f"{uuid4().hex}.pdf"
        try:
            return destination, destination.open("xb")
        except FileExistsError:
            continue

    raise OSError("Could not allocate a unique PDF filename")


def discard_uploaded_pdf(path: Path, upload_directory: Path | None = None) -> None:
    root = (upload_directory or UPLOAD_DIRECTORY).resolve()
    resolved_path = path.resolve()
    if resolved_path.parent != root:
        raise ValueError("Refusing to delete a file outside the uploads directory")
    resolved_path.unlink(missing_ok=True)


async def save_and_extract_pdf(upload: UploadFile) -> ProcessedPDF:
    destination = None
    completed = False

    try:
        destination, output_file = _create_unique_upload_file()
        file_size = 0
        digest = hashlib.sha256()

        with output_file:
            while chunk := await upload.read(READ_CHUNK_SIZE):
                file_size += len(chunk)
                if file_size > MAX_UPLOAD_SIZE:
                    raise UploadTooLargeError
                digest.update(chunk)
                output_file.write(chunk)

        if file_size == 0:
            raise EmptyPDFError

        try:
            document = pymupdf.open(
                stream=destination.read_bytes(),
                filetype="pdf",
            )
        except (pymupdf.FileDataError, RuntimeError, ValueError) as error:
            raise InvalidPDFError from error

        try:
            with document:
                if document.page_count == 0:
                    raise EmptyPDFError
                page_texts = []
                scanned_pages = []
                for page_number, page in enumerate(document, start=1):
                    page_text = page.get_text("text")
                    page_texts.append(page_text)
                    if not page_text.strip() and page.get_images(full=True):
                        scanned_pages.append(page_number)
        except (pymupdf.FileDataError, RuntimeError, ValueError) as error:
            raise PDFExtractionError from error

        if scanned_pages:
            raise ScannedPDFError
        if not any(text.strip() for text in page_texts):
            raise EmptyPDFError

        completed = True
        return ProcessedPDF(
            path=destination,
            page_texts=tuple(page_texts),
            sha256=digest.hexdigest(),
            character_count=sum(len(text) for text in page_texts),
        )
    finally:
        if not completed and destination is not None:
            destination.unlink(missing_ok=True)
