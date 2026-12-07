from functools import lru_cache

from fastapi import HTTPException

from app.config import get_settings
from app.ingestion.pipeline import DocumentIngestionPipeline
from app.ingestion.pdf_service import UPLOAD_DIRECTORY
from app.retrieval.chroma_store import ChromaStoreError, ChromaVectorStore
from app.retrieval.embeddings import GeminiEmbedder


@lru_cache(maxsize=1)
def get_ingestion_pipeline() -> DocumentIngestionPipeline:
    try:
        settings = get_settings()
        if settings.gemini_api_key is None:
            raise ValueError("Missing required setting: GEMINI_API_KEY")
        embedder = GeminiEmbedder(
            api_key=settings.gemini_api_key,
            model=settings.gemini_embedding_model,
            batch_size=settings.embedding_batch_size,
        )
        store = ChromaVectorStore(
            path=settings.chroma_path,
            collection_name=settings.chroma_collection,
        )
        return DocumentIngestionPipeline(
            embedder=embedder,
            store=store,
            chunk_size=settings.chunk_size,
            chunk_overlap=settings.chunk_overlap,
            embedding_batch_size=settings.embedding_batch_size,
            upload_directory=UPLOAD_DIRECTORY,
        )
    except (ValueError, ChromaStoreError, OSError) as error:
        raise HTTPException(
            status_code=503,
            detail=(
                "Document ingestion is not configured. Check the backend "
                "environment settings and ChromaDB storage."
            ),
        ) from error
