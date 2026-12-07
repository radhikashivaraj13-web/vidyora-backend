from dataclasses import dataclass
import math
from pathlib import Path
from typing import Any

import chromadb

from app.ingestion.chunking import DocumentChunk

REQUIRED_METADATA_FIELDS = {
    "document_id",
    "document_name",
    "chunk_id",
    "page_number",
    "class",
    "subject",
    "chapter",
    "source",
}
FILTER_FIELDS = {"document_id", "class", "subject", "chapter"}


class ChromaStoreError(Exception):
    pass


@dataclass(frozen=True)
class DocumentRecords:
    ids: list[str]
    metadatas: list[dict[str, Any]]


class ChromaVectorStore:
    def __init__(
        self,
        *,
        path: Path,
        collection_name: str,
        client: Any | None = None,
    ) -> None:
        try:
            self._client = (
                client
                if client is not None
                else chromadb.PersistentClient(path=str(path))
            )
            self._collection = self._client.get_or_create_collection(
                name=collection_name,
                metadata={"hnsw:space": "cosine"},
                embedding_function=None,
            )
        except Exception as error:
            raise ChromaStoreError("Could not initialize the ChromaDB collection") from error

    def close(self) -> None:
        try:
            self._client.close()
        except Exception as error:
            raise ChromaStoreError("Could not close the ChromaDB client") from error

    def add_chunks(
        self,
        chunks: list[DocumentChunk],
        embeddings: list[list[float]],
    ) -> None:
        if not chunks or len(chunks) != len(embeddings):
            raise ValueError("Chunks and embeddings must have matching nonzero lengths")

        dimensions = {len(embedding) for embedding in embeddings}
        if len(dimensions) != 1 or 0 in dimensions:
            raise ValueError("Embeddings must have one consistent, nonzero dimension")
        if any(
            not math.isfinite(value)
            for embedding in embeddings
            for value in embedding
        ):
            raise ValueError("Embeddings must contain only finite values")

        for chunk in chunks:
            missing = REQUIRED_METADATA_FIELDS.difference(chunk.metadata)
            if missing:
                raise ValueError(
                    f"Chunk metadata is missing required fields: {', '.join(sorted(missing))}"
                )
            if not chunk.text.strip():
                raise ValueError("Chunks must contain nonempty text")

        try:
            self._collection.add(
                ids=[chunk.chunk_id for chunk in chunks],
                documents=[chunk.text for chunk in chunks],
                metadatas=[chunk.metadata for chunk in chunks],
                embeddings=embeddings,
            )
        except Exception as error:
            raise ChromaStoreError("ChromaDB failed to store document chunks") from error

    def get_document_records(self, document_id: str) -> DocumentRecords:
        try:
            result = self._collection.get(
                where={"document_id": {"$eq": document_id}},
                include=["metadatas"],
            )
        except Exception as error:
            raise ChromaStoreError("ChromaDB failed to read document records") from error

        return DocumentRecords(
            ids=result.get("ids", []),
            metadatas=[
                metadata or {}
                for metadata in result.get("metadatas", [])
            ],
        )

    def get_all_document_records(self) -> DocumentRecords:
        try:
            result = self._collection.get(include=["metadatas"])
        except Exception as error:
            raise ChromaStoreError("ChromaDB failed to list document records") from error

        return DocumentRecords(
            ids=result.get("ids", []),
            metadatas=[
                metadata or {}
                for metadata in result.get("metadatas", [])
            ],
        )

    def delete_document_records(self, document_id: str) -> DocumentRecords:
        records = self.get_document_records(document_id)
        if not records.ids:
            return records
        try:
            self._collection.delete(ids=records.ids)
        except Exception as error:
            raise ChromaStoreError("ChromaDB failed to delete document records") from error
        return records

    def get_chunks(
        self,
        *,
        document_id: str | None = None,
        class_name: str | None = None,
        subject: str | None = None,
        chapter: str | None = None,
    ) -> dict[str, Any]:
        filters = {
            "document_id": document_id,
            "class": class_name,
            "subject": subject,
            "chapter": chapter,
        }
        where = self._build_where(filters)
        try:
            return self._collection.get(
                where=where,
                include=["documents", "metadatas"],
            )
        except Exception as error:
            raise ChromaStoreError("ChromaDB failed to retrieve chunks") from error

    def query(
        self,
        query_embedding: list[float],
        *,
        top_k: int = 5,
        document_id: str | None = None,
        class_name: str | None = None,
        subject: str | None = None,
        chapter: str | None = None,
    ) -> dict[str, Any]:
        if top_k < 1:
            raise ValueError("top_k must be positive")
        if not query_embedding or not all(
            math.isfinite(value) for value in query_embedding
        ):
            raise ValueError("query_embedding must contain finite values")

        where = self._build_where(
            {
                "document_id": document_id,
                "class": class_name,
                "subject": subject,
                "chapter": chapter,
            }
        )
        try:
            return self._collection.query(
                query_embeddings=[query_embedding],
                n_results=top_k,
                where=where,
                include=["documents", "metadatas", "distances"],
            )
        except Exception as error:
            raise ChromaStoreError("ChromaDB retrieval query failed") from error

    @staticmethod
    def _build_where(filters: dict[str, str | None]) -> dict[str, Any] | None:
        conditions = []
        for key, value in filters.items():
            if value is None:
                continue
            if key not in FILTER_FIELDS:
                raise ValueError(f"Unsupported metadata filter: {key}")
            conditions.append({key: {"$eq": value}})

        if not conditions:
            return None
        if len(conditions) == 1:
            return conditions[0]
        return {"$and": conditions}
