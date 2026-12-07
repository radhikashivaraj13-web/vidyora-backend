from dataclasses import dataclass
import re
import unicodedata


@dataclass(frozen=True)
class DocumentChunk:
    chunk_id: str
    text: str
    metadata: dict[str, str | int]


def clean_text(text: str) -> str:
    normalized = unicodedata.normalize("NFC", text).replace("\x00", "")
    normalized = normalized.replace("\r\n", "\n").replace("\r", "\n")
    normalized = re.sub(r"[ \t]+\n", "\n", normalized)
    normalized = re.sub(r"\n{3,}", "\n\n", normalized)
    return normalized.strip()


def split_text(text: str, chunk_size: int, chunk_overlap: int) -> list[str]:
    if chunk_size <= 0 or chunk_overlap < 0 or chunk_overlap >= chunk_size:
        raise ValueError("chunk_size must be positive and greater than chunk_overlap")

    cleaned = clean_text(text)
    if not cleaned:
        return []

    chunks = []
    start = 0
    step = chunk_size - chunk_overlap
    while start < len(cleaned):
        end = min(start + chunk_size, len(cleaned))
        chunk = cleaned[start:end]
        if chunk.strip():
            chunks.append(chunk)
        if end == len(cleaned):
            break
        start += step
    return chunks


def build_document_chunks(
    page_texts: tuple[str, ...] | list[str],
    *,
    document_id: str,
    document_name: str,
    class_name: str,
    subject: str,
    chapter: str,
    source: str,
    stored_filename: str,
    content_sha256: str,
    chunk_size: int,
    chunk_overlap: int,
) -> list[DocumentChunk]:
    chunks = []
    for page_number, page_text in enumerate(page_texts, start=1):
        page_chunks = split_text(page_text, chunk_size, chunk_overlap)
        for chunk_number, text in enumerate(page_chunks, start=1):
            chunk_id = f"{document_id}:p{page_number}:c{chunk_number}"
            metadata: dict[str, str | int] = {
                "document_id": document_id,
                "document_name": document_name,
                "chunk_id": chunk_id,
                "page_number": page_number,
                "class": class_name,
                "subject": subject,
                "chapter": chapter,
                "source": source,
                "stored_filename": stored_filename,
                "content_sha256": content_sha256,
            }
            chunks.append(DocumentChunk(chunk_id=chunk_id, text=text, metadata=metadata))
    return chunks
