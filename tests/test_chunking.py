import unittest

from app.ingestion.chunking import build_document_chunks, clean_text, split_text


class ChunkingTests(unittest.TestCase):
    def test_chunks_overlap_without_losing_text(self) -> None:
        text = "0123456789" * 150
        chunks = split_text(text, chunk_size=700, chunk_overlap=100)

        self.assertGreater(len(chunks), 1)
        self.assertEqual(chunks[0][-100:], chunks[1][:100])
        reconstructed = chunks[0] + "".join(chunk[100:] for chunk in chunks[1:])
        self.assertEqual(reconstructed, clean_text(text))

    def test_empty_text_does_not_create_chunks(self) -> None:
        self.assertEqual(split_text(" \n\t ", chunk_size=700, chunk_overlap=100), [])

    def test_chunk_metadata_preserves_page_and_document_fields(self) -> None:
        chunks = build_document_chunks(
            ["First page text", "Second page text"],
            document_id="document-id",
            document_name="notes.pdf",
            class_name="8",
            subject="Mathematics",
            chapter="Fractions",
            source="notes.pdf",
            stored_filename="a" * 32 + ".pdf",
            content_sha256="digest",
            chunk_size=700,
            chunk_overlap=100,
        )

        self.assertEqual([chunk.metadata["page_number"] for chunk in chunks], [1, 2])
        for chunk in chunks:
            self.assertEqual(chunk.metadata["document_id"], "document-id")
            self.assertEqual(chunk.metadata["chunk_id"], chunk.chunk_id)
            self.assertEqual(chunk.metadata["class"], "8")
            self.assertEqual(chunk.metadata["subject"], "Mathematics")
            self.assertEqual(chunk.metadata["chapter"], "Fractions")
            self.assertEqual(chunk.metadata["source"], "notes.pdf")


if __name__ == "__main__":
    unittest.main()
