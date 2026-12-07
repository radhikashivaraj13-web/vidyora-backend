from base64 import b64decode
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pymupdf
from starlette.datastructures import UploadFile

from app.ingestion.pdf_service import (
    EmptyPDFError,
    InvalidPDFError,
    ScannedPDFError,
    UploadTooLargeError,
    save_and_extract_pdf,
)


def create_pdf(*page_texts: str) -> bytes:
    document = pymupdf.open()
    for text in page_texts:
        page = document.new_page()
        if text:
            page.insert_text((72, 72), text)
    contents = document.tobytes()
    document.close()
    return contents


class PDFServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_extracts_text_page_by_page_and_hashes_source(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            upload_directory = Path(temporary_directory)
            with patch(
                "app.ingestion.pdf_service.UPLOAD_DIRECTORY", upload_directory
            ):
                result = await save_and_extract_pdf(
                    UploadFile(
                        filename="lesson.pdf",
                        file=BytesIO(create_pdf("First page", "Second page")),
                    )
                )

            self.assertEqual(len(result.page_texts), 2)
            self.assertIn("First page", result.page_texts[0])
            self.assertIn("Second page", result.page_texts[1])
            self.assertEqual(result.character_count, sum(map(len, result.page_texts)))
            self.assertEqual(len(result.sha256), 64)
            self.assertTrue(result.path.is_file())

    async def test_rejects_invalid_and_empty_pdfs_without_retaining_files(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            upload_directory = Path(temporary_directory)
            with patch(
                "app.ingestion.pdf_service.UPLOAD_DIRECTORY", upload_directory
            ):
                with self.assertRaises(InvalidPDFError):
                    await save_and_extract_pdf(
                        UploadFile(filename="invalid.pdf", file=BytesIO(b"not a pdf"))
                    )
                with self.assertRaises(EmptyPDFError):
                    await save_and_extract_pdf(
                        UploadFile(filename="empty.pdf", file=BytesIO(b""))
                    )

            self.assertEqual(list(upload_directory.iterdir()), [])

    async def test_reports_scanned_pdf_as_requiring_ocr(self) -> None:
        image_bytes = b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/l3sAAAAASUVORK5CYII="
        )
        document = pymupdf.open()
        page = document.new_page()
        page.insert_image(page.rect, stream=image_bytes)
        contents = document.tobytes()
        document.close()

        with tempfile.TemporaryDirectory() as temporary_directory:
            upload_directory = Path(temporary_directory)
            with patch(
                "app.ingestion.pdf_service.UPLOAD_DIRECTORY", upload_directory
            ):
                with self.assertRaises(ScannedPDFError):
                    await save_and_extract_pdf(
                        UploadFile(filename="scan.pdf", file=BytesIO(contents))
                    )
            self.assertEqual(list(upload_directory.iterdir()), [])

    async def test_enforces_size_limit_during_streaming(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            upload_directory = Path(temporary_directory)
            with (
                patch(
                    "app.ingestion.pdf_service.UPLOAD_DIRECTORY", upload_directory
                ),
                patch("app.ingestion.pdf_service.MAX_UPLOAD_SIZE", 10),
            ):
                with self.assertRaises(UploadTooLargeError):
                    await save_and_extract_pdf(
                        UploadFile(
                            filename="large.pdf",
                            file=BytesIO(create_pdf("A PDF larger than ten bytes")),
                        )
                    )
            self.assertEqual(list(upload_directory.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
