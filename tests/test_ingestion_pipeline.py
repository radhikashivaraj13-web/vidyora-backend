from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pymupdf
from fastapi.testclient import TestClient
from starlette.datastructures import UploadFile

from app.auth.dependencies import get_auth_store
from app.auth.store import AuthStore
from app.ingestion.dependencies import get_ingestion_pipeline
from app.ingestion.pdf_service import save_and_extract_pdf
from app.ingestion.pipeline import DocumentIngestionPipeline
from app.main import app
from app.retrieval.chroma_store import ChromaVectorStore
from app.retrieval.embeddings import GeminiEmbeddingError


def create_pdf(text: str) -> bytes:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), text)
    contents = document.tobytes()
    document.close()
    return contents


class FakeEmbedder:
    def __init__(self, fail_on_call: int | None = None) -> None:
        self.batch_size = 32
        self.call_count = 0
        self.fail_on_call = fail_on_call

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.call_count += 1
        if self.call_count == self.fail_on_call:
            raise GeminiEmbeddingError("mock embedding failure")
        return [[float(len(text)), 0.5, 0.25] for text in texts]


class DocumentPipelineTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.upload_directory = self.root / "uploads"
        self.upload_directory.mkdir()
        self.upload_patch = patch(
            "app.ingestion.pdf_service.UPLOAD_DIRECTORY", self.upload_directory
        )
        self.upload_patch.start()
        self.addCleanup(self.upload_patch.stop)
        self.addCleanup(self.temporary_directory.cleanup)
        self.embedder = FakeEmbedder()
        self.store = ChromaVectorStore(
            path=self.root / "chroma_db",
            collection_name="test_pipeline_documents",
        )
        self.pipeline = DocumentIngestionPipeline(
            embedder=self.embedder,
            store=self.store,
            chunk_size=100,
            chunk_overlap=10,
            upload_directory=self.upload_directory,
        )

    async def _process(self, data: bytes):
        return await save_and_extract_pdf(
            UploadFile(filename="teacher-notes.pdf", file=BytesIO(data))
        )

    async def asyncTearDown(self) -> None:
        self.store.close()

    async def test_duplicate_upload_avoids_reembedding_and_delete_removes_document(self):
        data = create_pdf("Teacher-approved algebra notes for class eight.")
        first_pdf = await self._process(data)
        first = await self.pipeline.ingest(
            first_pdf,
            filename="teacher-notes.pdf",
            class_name="8",
            subject="Mathematics",
            chapter="Algebra",
        )

        duplicate_pdf = await self._process(data)
        duplicate = await self.pipeline.ingest(
            duplicate_pdf,
            filename="teacher-notes.pdf",
            class_name="8",
            subject="Mathematics",
            chapter="Algebra",
        )

        self.assertEqual(first.upload_status, "uploaded")
        self.assertEqual(duplicate.upload_status, "duplicate")
        self.assertEqual(first.document_id, duplicate.document_id)
        self.assertEqual(self.embedder.call_count, 1)
        self.assertEqual(len(list(self.upload_directory.glob("*.pdf"))), 1)

        deleted_chunks = await self.pipeline.delete_document(first.document_id)
        self.assertEqual(deleted_chunks, first.generated_chunks)
        self.assertEqual(self.store.get_document_records(first.document_id).ids, [])
        self.assertEqual(list(self.upload_directory.glob("*.pdf")), [])

    async def test_embedding_failure_rolls_back_partial_chunks_and_uploaded_file(self):
        self.embedder.fail_on_call = 2
        self.pipeline.embedding_batch_size = 1
        data = create_pdf("Algebra " * 120)
        processed = await self._process(data)

        with self.assertRaises(GeminiEmbeddingError):
            await self.pipeline.ingest(
                processed,
                filename="teacher-notes.pdf",
                class_name="8",
                subject="Mathematics",
                chapter="Algebra",
            )

        self.assertEqual(self.store.get_chunks()["ids"], [])
        self.assertEqual(list(self.upload_directory.glob("*.pdf")), [])


class DocumentAPITests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.upload_directory = self.root / "uploads"
        self.upload_directory.mkdir()
        self.upload_patch = patch(
            "app.ingestion.pdf_service.UPLOAD_DIRECTORY", self.upload_directory
        )
        self.upload_patch.start()
        self.store = ChromaVectorStore(
            path=self.root / "chroma_db",
            collection_name="test_api_documents",
        )
        self.pipeline = DocumentIngestionPipeline(
            embedder=FakeEmbedder(),
            store=self.store,
            upload_directory=self.upload_directory,
        )
        self.auth_store = AuthStore(self.root / "auth.sqlite3")
        self.teacher = self.auth_store.provision_teacher(
            full_name="Test Teacher",
            email="teacher@example.test",
            password="a-secure-teacher-passphrase",
        )
        app.dependency_overrides[get_auth_store] = lambda: self.auth_store
        app.dependency_overrides[get_ingestion_pipeline] = lambda: self.pipeline
        self.client = TestClient(app)
        logged_in = self.client.post(
            "/auth/login",
            json={
                "email": "teacher@example.test",
                "password": "a-secure-teacher-passphrase",
            },
        )
        if logged_in.status_code != 200:
            raise AssertionError(logged_in.text)

    def tearDown(self) -> None:
        self.client.close()
        app.dependency_overrides.clear()
        self.pipeline.store.close()
        self.upload_patch.stop()
        self.temporary_directory.cleanup()

    def test_upload_duplicate_delete_and_cors(self) -> None:
        data = create_pdf("Teacher notes: solving a simple equation.")
        form = {
            "class": "8",
            "subject": "Mathematics",
            "chapter": "Algebra",
        }

        uploaded = self.client.post(
            "/documents/upload",
            data=form,
            files={"file": ("equations.pdf", data, "application/pdf")},
        )
        self.assertEqual(uploaded.status_code, 201)
        result = uploaded.json()
        self.assertEqual(result["upload_status"], "uploaded")
        self.assertEqual(result["original_filename"], "equations.pdf")
        self.assertGreater(result["generated_chunks"], 0)
        self.assertEqual(result["stored_embeddings"], result["generated_chunks"])
        self.assertNotIn("extracted_text", result)

        listed = self.client.get("/documents")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(
            listed.json(),
            [
                {
                    "document_id": result["document_id"],
                    "original_filename": "equations.pdf",
                    "page_count": 1,
                    "chunk_count": result["generated_chunks"],
                }
            ],
        )

        duplicate = self.client.post(
            "/documents/upload",
            data=form,
            files={"file": ("equations.pdf", data, "application/pdf")},
        )
        self.assertEqual(duplicate.status_code, 200)
        self.assertEqual(duplicate.json()["upload_status"], "duplicate")

        cors = self.client.options(
            "/documents/upload",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "POST",
            },
        )
        self.assertEqual(
            cors.headers.get("access-control-allow-origin"),
            "http://localhost:5173",
        )

        deleted = self.client.delete(f"/documents/{result['document_id']}")
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(deleted.json()["status"], "deleted")
        self.assertEqual(list(self.upload_directory.glob("*.pdf")), [])
        self.assertEqual(self.client.get("/documents").json(), [])

    def test_upload_and_document_listing_work_with_default_scope(self) -> None:
        uploaded = self.client.post(
            "/documents/upload",
            files={
                "file": (
                    "quick-notes.pdf",
                    create_pdf("Fractions and decimals."),
                    "application/pdf",
                )
            },
        )

        self.assertEqual(uploaded.status_code, 201)
        self.assertEqual(uploaded.json()["upload_status"], "uploaded")
        listing = self.client.get("/documents")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.json()[0]["original_filename"], "quick-notes.pdf")

    def test_authenticated_student_can_list_and_upload_documents(self) -> None:
        self.client.post("/auth/logout")
        student = self.client.post(
            "/auth/register",
            json={
                "full_name": "Test Student",
                "email": "student@example.test",
                "password": "a-secure-student-passphrase",
                "confirm_password": "a-secure-student-passphrase",
                "role": "student",
            },
        )
        self.assertEqual(student.status_code, 201)
        self.assertEqual(self.client.get("/documents").status_code, 200)
        response = self.client.post(
            "/documents/upload",
            files={
                "file": (
                    "student-notes.pdf",
                    create_pdf("Student uploads are not allowed."),
                    "application/pdf",
                )
            },
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.client.get("/documents").json()[0]["original_filename"], "student-notes.pdf")


if __name__ == "__main__":
    unittest.main()
