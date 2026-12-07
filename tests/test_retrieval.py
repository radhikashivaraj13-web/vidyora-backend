from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace

from app.ingestion.chunking import build_document_chunks
from app.retrieval.chroma_store import ChromaVectorStore
from app.retrieval.embeddings import GeminiEmbedder


class FakeModels:
    def __init__(self) -> None:
        self.calls = []

    def embed_content(self, *, model, contents, config):
        self.calls.append((model, list(contents), config.task_type))
        return SimpleNamespace(
            embeddings=[
                SimpleNamespace(values=[float(len(text)), 0.25, 0.75])
                for text in contents
            ]
        )


class FakeGenAIClient:
    def __init__(self) -> None:
        self.models = FakeModels()


def make_chunk(document_id: str = "doc-1"):
    return build_document_chunks(
        ["Teacher-approved mathematics notes"],
        document_id=document_id,
        document_name="notes.pdf",
        class_name="8",
        subject="Mathematics",
        chapter="Algebra",
        source="notes.pdf",
        stored_filename="b" * 32 + ".pdf",
        content_sha256="content-hash",
        chunk_size=700,
        chunk_overlap=100,
    )[0]


class EmbeddingTests(unittest.TestCase):
    def test_generates_batched_document_embeddings_with_retrieval_task(self) -> None:
        client = FakeGenAIClient()
        embedder = GeminiEmbedder(model="gemini-embedding-001", batch_size=2, client=client)

        vectors = embedder.embed_documents(["one", "two", "three"])

        self.assertEqual(len(vectors), 3)
        self.assertEqual(len(client.models.calls), 2)
        self.assertTrue(
            all(call[2] == "RETRIEVAL_DOCUMENT" for call in client.models.calls)
        )

    def test_query_embedding_uses_query_task_type(self) -> None:
        client = FakeGenAIClient()
        embedder = GeminiEmbedder(model="gemini-embedding-001", client=client)

        vector = embedder.embed_query("What is a variable?")

        self.assertEqual(len(vector), 3)
        self.assertEqual(client.models.calls[0][2], "RETRIEVAL_QUERY")


class ChromaStoreTests(unittest.TestCase):
    def test_persistent_insert_filters_and_delete(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "chroma_db"
            chunk = make_chunk()
            store = ChromaVectorStore(
                path=path,
                collection_name="test_teacher_documents",
            )
            reopened_store = None
            try:
                store.add_chunks([chunk], [[0.1, 0.2, 0.3]])

                reopened_store = ChromaVectorStore(
                    path=path,
                    collection_name="test_teacher_documents",
                )
                results = reopened_store.get_chunks(
                    class_name="8",
                    subject="Mathematics",
                    chapter="Algebra",
                )
                self.assertEqual(results["ids"], [chunk.chunk_id])
                self.assertEqual(results["metadatas"][0]["page_number"], 1)
                self.assertEqual(results["metadatas"][0]["class"], "8")
                self.assertEqual(results["metadatas"][0]["subject"], "Mathematics")
                self.assertEqual(results["metadatas"][0]["chapter"], "Algebra")
                self.assertEqual(results["metadatas"][0]["source"], "notes.pdf")

                query = reopened_store.query(
                    [0.1, 0.2, 0.3],
                    top_k=1,
                    document_id="doc-1",
                )
                self.assertEqual(query["ids"][0], [chunk.chunk_id])

                deleted = reopened_store.delete_document_records("doc-1")
                self.assertEqual(deleted.ids, [chunk.chunk_id])
                self.assertEqual(reopened_store.get_document_records("doc-1").ids, [])
            finally:
                if reopened_store is not None:
                    reopened_store.close()
                store.close()


if __name__ == "__main__":
    unittest.main()
