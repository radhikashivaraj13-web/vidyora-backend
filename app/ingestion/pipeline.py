import asyncio
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from uuid import NAMESPACE_URL, uuid5

from app.ingestion.chunking import DocumentChunk, build_document_chunks
from app.ingestion.pdf_service import (
    UPLOAD_DIRECTORY,
    ProcessedPDF,
    discard_uploaded_pdf,
)
from app.retrieval.chroma_store import ChromaStoreError, ChromaVectorStore
from app.retrieval.embeddings import GeminiEmbedder


class EmptyDocumentTextError(Exception):
    pass


class DocumentNotFoundError(Exception):
    pass


class InvalidStoredFilenameError(Exception):
    pass


class DocumentCleanupError(Exception):
    pass


@dataclass(frozen=True)
class IngestionResult:
    upload_status: Literal["uploaded", "duplicate"]
    document_id: str
    filename: str
    page_count: int
    extracted_characters: int
    generated_chunks: int
    stored_embeddings: int


@dataclass(frozen=True)
class StoredDocument:
    document_id: str
    original_filename: str
    page_count: int
    chunk_count: int


class DocumentIngestionPipeline:
    def __init__(
        self,
        *,
        embedder: GeminiEmbedder,
        store: ChromaVectorStore,
        chunk_size: int = 700,
        chunk_overlap: int = 100,
        embedding_batch_size: int = 32,
        upload_directory: Path = UPLOAD_DIRECTORY,
    ) -> None:
        if chunk_size <= 0 or chunk_overlap < 0 or chunk_overlap >= chunk_size:
            raise ValueError("chunk_size must be positive and greater than chunk_overlap")
        if not 1 <= embedding_batch_size <= 100:
            raise ValueError("embedding_batch_size must be between 1 and 100")

        self.embedder = embedder
        self.store = store
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.embedding_batch_size = embedding_batch_size
        self.upload_directory = upload_directory
        self._document_lock = asyncio.Lock()

    async def ingest(
        self,
        pdf: ProcessedPDF,
        *,
        filename: str,
        class_name: str,
        subject: str,
        chapter: str,
    ) -> IngestionResult:
        identity = json.dumps(
            [
                pdf.sha256,
                filename,
                class_name,
                subject,
                chapter,
            ],
            ensure_ascii=False,
            separators=(",", ":"),
        )
        document_id = str(uuid5(NAMESPACE_URL, identity))
        chunks = build_document_chunks(
            pdf.page_texts,
            document_id=document_id,
            document_name=filename,
            class_name=class_name,
            subject=subject,
            chapter=chapter,
            source=filename,
            stored_filename=pdf.path.name,
            content_sha256=pdf.sha256,
            chunk_size=self.chunk_size,
            chunk_overlap=self.chunk_overlap,
        )
        if not chunks:
            await asyncio.to_thread(
                discard_uploaded_pdf, pdf.path, self.upload_directory
            )
            raise EmptyDocumentTextError

        async with self._document_lock:
            ingestion_succeeded = False
            records_may_exist = False
            try:
                existing = await asyncio.to_thread(
                    self.store.get_document_records, document_id
                )
                expected_chunk_ids = {chunk.chunk_id for chunk in chunks}
                if set(existing.ids) == expected_chunk_ids:
                    await asyncio.to_thread(
                        discard_uploaded_pdf, pdf.path, self.upload_directory
                    )
                    ingestion_succeeded = True
                    return IngestionResult(
                        upload_status="duplicate",
                        document_id=document_id,
                        filename=filename,
                        page_count=len(pdf.page_texts),
                        extracted_characters=pdf.character_count,
                        generated_chunks=len(chunks),
                        stored_embeddings=len(existing.ids),
                    )

                if existing.ids:
                    previous_paths = [
                        self._stored_pdf_path(filename)
                        for filename in {
                            metadata.get("stored_filename")
                            for metadata in existing.metadatas
                            if metadata.get("stored_filename")
                        }
                    ]
                    await asyncio.to_thread(
                        self.store.delete_document_records, document_id
                    )
                    for previous_path in previous_paths:
                        await asyncio.to_thread(
                            discard_uploaded_pdf,
                            previous_path,
                            self.upload_directory,
                        )

                for start in range(0, len(chunks), self.embedding_batch_size):
                    batch = chunks[start : start + self.embedding_batch_size]
                    embeddings = await asyncio.to_thread(
                        self.embedder.embed_documents,
                        [chunk.text for chunk in batch],
                    )
                    records_may_exist = True
                    await asyncio.to_thread(self.store.add_chunks, batch, embeddings)
                ingestion_succeeded = True
            finally:
                if not ingestion_succeeded:
                    try:
                        if records_may_exist:
                            await asyncio.to_thread(
                                self.store.delete_document_records, document_id
                            )
                    finally:
                        await asyncio.to_thread(
                            discard_uploaded_pdf, pdf.path, self.upload_directory
                        )

        return IngestionResult(
            upload_status="uploaded",
            document_id=document_id,
            filename=filename,
            page_count=len(pdf.page_texts),
            extracted_characters=pdf.character_count,
            generated_chunks=len(chunks),
            stored_embeddings=len(chunks),
        )

    async def list_documents(self) -> list[StoredDocument]:
        records = await asyncio.to_thread(self.store.get_all_document_records)
        grouped: dict[str, tuple[str, set[int], int]] = {}
        for metadata in records.metadatas:
            document_id = metadata.get("document_id")
            document_name = metadata.get("document_name")
            page_number = metadata.get("page_number")
            if (
                not isinstance(document_id, str)
                or not isinstance(document_name, str)
                or not isinstance(page_number, int)
            ):
                raise ChromaStoreError(
                    "ChromaDB returned incomplete document listing metadata"
                )

            existing = grouped.get(document_id)
            if existing is None:
                grouped[document_id] = (document_name, {page_number}, 1)
                continue
            original_filename, pages, chunk_count = existing
            if original_filename != document_name:
                raise ChromaStoreError(
                    "ChromaDB returned inconsistent document names"
                )
            pages.add(page_number)
            grouped[document_id] = (original_filename, pages, chunk_count + 1)

        return [
            StoredDocument(
                document_id=document_id,
                original_filename=details[0],
                page_count=len(details[1]),
                chunk_count=details[2],
            )
            for document_id, details in sorted(
                grouped.items(),
                key=lambda item: item[1][0].casefold(),
            )
        ]

    async def delete_document(self, document_id: str) -> int:
        async with self._document_lock:
            records = await asyncio.to_thread(
                self.store.get_document_records, document_id
            )
            if not records.ids:
                raise DocumentNotFoundError

            stored_filenames = {
                metadata.get("stored_filename")
                for metadata in records.metadatas
                if metadata.get("stored_filename")
            }
            stored_paths = [
                self._stored_pdf_path(filename) for filename in stored_filenames
            ]

            deleted = await asyncio.to_thread(
                self.store.delete_document_records, document_id
            )
            if not deleted.ids:
                raise DocumentNotFoundError

            for stored_path in stored_paths:
                try:
                    await asyncio.to_thread(
                        discard_uploaded_pdf, stored_path, self.upload_directory
                    )
                except OSError as error:
                    raise DocumentCleanupError from error

            return len(deleted.ids)

    def _stored_pdf_path(self, filename: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{32}\.pdf", filename):
            raise InvalidStoredFilenameError
        path = self.upload_directory / filename
        if path.resolve().parent != self.upload_directory.resolve():
            raise InvalidStoredFilenameError
        return path
