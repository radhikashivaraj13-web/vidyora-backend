import logging
from pathlib import Path
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel

from app.auth.dependencies import get_current_user, require_trusted_origin
from app.auth.store import AuthenticatedUser
from app.ingestion.dependencies import get_ingestion_pipeline
from app.ingestion.pipeline import (
    DocumentCleanupError,
    DocumentIngestionPipeline,
    DocumentNotFoundError,
    EmptyDocumentTextError,
    InvalidStoredFilenameError,
)
from app.ingestion.pdf_service import (
    MAX_UPLOAD_SIZE,
    EmptyPDFError,
    InvalidPDFError,
    PDFExtractionError,
    ScannedPDFError,
    UploadTooLargeError,
    save_and_extract_pdf,
)
from app.retrieval.chroma_store import ChromaStoreError
from app.retrieval.embeddings import GeminiEmbeddingError

logger = logging.getLogger(__name__)
router = APIRouter()
DEFAULT_CLASS = "8"
DEFAULT_SUBJECT = "Mathematics"
DEFAULT_CHAPTER = "Squares and Cubes"


class DocumentUploadResponse(BaseModel):
    original_filename: str
    upload_status: Literal["uploaded", "duplicate"]
    document_id: str
    page_count: int
    extracted_characters: int
    generated_chunks: int
    stored_embeddings: int


class DocumentDeleteResponse(BaseModel):
    document_id: str
    deleted_chunks: int
    status: Literal["deleted"]


class DocumentListItem(BaseModel):
    document_id: str
    original_filename: str
    page_count: int
    chunk_count: int


@router.get(
    "/documents",
    response_model=list[DocumentListItem],
    tags=["documents"],
    summary="List ingested teacher documents",
)
async def list_documents(
    pipeline: DocumentIngestionPipeline = Depends(get_ingestion_pipeline),
    user: AuthenticatedUser = Depends(get_current_user),
) -> list[DocumentListItem]:
    try:
        documents = await pipeline.list_documents()
    except ChromaStoreError as error:
        logger.error("ChromaDB document listing failed")
        raise HTTPException(
            status_code=503,
            detail="ChromaDB could not list the uploaded documents.",
        ) from error

    return [
        DocumentListItem(
            document_id=document.document_id,
            original_filename=document.original_filename,
            page_count=document.page_count,
            chunk_count=document.chunk_count,
        )
        for document in documents
    ]


@router.post(
    "/documents/upload",
    response_model=DocumentUploadResponse,
    status_code=201,
    tags=["documents"],
    summary="Upload and ingest a teacher PDF",
    description=(
        "Upload a PDF into the shared teacher library. Existing educational scope "
        "defaults are applied automatically; legacy class, subject, and chapter "
        "form fields remain optional. The backend extracts page text, chunks it, "
        "generates Gemini document embeddings, and stores chunks in persistent ChromaDB."
    ),
)
async def upload_document(
    response: Response,
    file: UploadFile = File(..., description="PDF study material, maximum 10 MiB"),
    class_name: str = Form(DEFAULT_CLASS, alias="class", min_length=1, max_length=128),
    subject: str = Form(DEFAULT_SUBJECT, min_length=1, max_length=128),
    chapter: str = Form(DEFAULT_CHAPTER, min_length=1, max_length=128),
    pipeline: DocumentIngestionPipeline = Depends(get_ingestion_pipeline),
    user: AuthenticatedUser = Depends(get_current_user),
    _: None = Depends(require_trusted_origin),
) -> DocumentUploadResponse:
    try:
        original_filename = file.filename
        if not original_filename or Path(original_filename).suffix.lower() != ".pdf":
            raise HTTPException(
                status_code=415,
                detail="Only files with a .pdf extension are accepted.",
            )

        if file.size is not None and file.size > MAX_UPLOAD_SIZE:
            raise HTTPException(
                status_code=413,
                detail="The PDF exceeds the 10 MiB upload limit.",
            )

        metadata = {
            "class": class_name.strip(),
            "subject": subject.strip(),
            "chapter": chapter.strip(),
        }
        if any(not value for value in metadata.values()):
            raise HTTPException(
                status_code=422,
                detail="Class, subject, and chapter must not be blank.",
            )

        processed_pdf = await save_and_extract_pdf(file)
        result = await pipeline.ingest(
            processed_pdf,
            filename=original_filename,
            class_name=metadata["class"],
            subject=metadata["subject"],
            chapter=metadata["chapter"],
        )
    except UploadTooLargeError as error:
        raise HTTPException(
            status_code=413,
            detail="The PDF exceeds the 10 MiB upload limit.",
        ) from error
    except InvalidPDFError as error:
        raise HTTPException(
            status_code=400,
            detail="The uploaded file is not a valid PDF.",
        ) from error
    except ScannedPDFError as error:
        raise HTTPException(
            status_code=422,
            detail="This PDF contains scanned pages; OCR is required before ingestion.",
        ) from error
    except EmptyPDFError as error:
        raise HTTPException(
            status_code=422,
            detail="The PDF is empty or contains no extractable text.",
        ) from error
    except PDFExtractionError as error:
        logger.exception("Failed to extract text from uploaded PDF")
        raise HTTPException(
            status_code=500,
            detail="Text extraction failed for the uploaded PDF.",
        ) from error
    except EmptyDocumentTextError as error:
        raise HTTPException(
            status_code=422,
            detail="No text remained after cleaning the extracted PDF content.",
        ) from error
    except GeminiEmbeddingError as error:
        logger.error("Gemini embedding request failed")
        raise HTTPException(
            status_code=502,
            detail=(
                "Gemini could not generate embeddings. Check the configured model "
                "and API credentials; retry if the issue is transient."
            ),
        ) from error
    except ChromaStoreError as error:
        logger.error("ChromaDB document operation failed")
        raise HTTPException(
            status_code=503,
            detail="ChromaDB could not complete the document operation.",
        ) from error
    except OSError as error:
        logger.exception("Failed to save uploaded PDF")
        raise HTTPException(
            status_code=500,
            detail="The uploaded PDF could not be saved or cleaned up.",
        ) from error
    finally:
        await file.close()

    response.status_code = 200 if result.upload_status == "duplicate" else 201
    return DocumentUploadResponse(
        original_filename=result.filename,
        upload_status=result.upload_status,
        document_id=result.document_id,
        page_count=result.page_count,
        extracted_characters=result.extracted_characters,
        generated_chunks=result.generated_chunks,
        stored_embeddings=result.stored_embeddings,
    )


@router.delete(
    "/documents/{document_id}",
    response_model=DocumentDeleteResponse,
    tags=["documents"],
    summary="Delete an ingested document",
    description="Delete a document's ChromaDB chunks and its stored uploaded PDF.",
)
async def delete_document(
    document_id: UUID,
    pipeline: DocumentIngestionPipeline = Depends(get_ingestion_pipeline),
    user: AuthenticatedUser = Depends(get_current_user),
    _: None = Depends(require_trusted_origin),
) -> DocumentDeleteResponse:
    try:
        deleted_chunks = await pipeline.delete_document(str(document_id))
    except DocumentNotFoundError as error:
        raise HTTPException(
            status_code=404,
            detail="No ingested document was found for this document_id.",
        ) from error
    except (InvalidStoredFilenameError, DocumentCleanupError, OSError) as error:
        logger.error("Document deletion could not complete safely")
        raise HTTPException(
            status_code=500,
            detail="The document deletion could not be completed safely.",
        ) from error
    except ChromaStoreError as error:
        logger.error("ChromaDB document deletion failed")
        raise HTTPException(
            status_code=503,
            detail="ChromaDB could not delete the document records.",
        ) from error

    return DocumentDeleteResponse(
        document_id=str(document_id),
        deleted_chunks=deleted_chunks,
        status="deleted",
    )
