import asyncio
import logging
import os
import re
import traceback
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from app.auth.dependencies import get_current_user, require_trusted_origin
from app.auth.store import AuthenticatedUser
from app.chat.dependencies import get_chat_service, get_conversation_store
from app.chat.gemini import ChatModelError
from app.chat.memory import ConversationAccessError, SQLiteConversationStore
from app.chat.models import (
    ChatRequest,
    ChatResponse,
    ConversationResponse,
    ConversationSummary,
)
from app.chat.service import ChatRAGService
from app.retrieval.chroma_store import ChromaStoreError
from app.retrieval.embeddings import GeminiEmbeddingError

logger = logging.getLogger(__name__)
router = APIRouter()
SECRET_PATTERNS = (
    re.compile(r"""(?i)(authorization["']?\s*[:=]\s*["']?)[^\r\n,;}'"]+"""),
    re.compile(r"(?i)((?:x-goog-api-key|api[_ -]?key)\s*[:=]\s*)[^\s,;]+"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"),
)


def _sanitize_error_text(value: str) -> str:
    api_key = os.getenv("GEMINI_API_KEY")
    if api_key:
        value = value.replace(api_key, "[REDACTED]")
    for pattern in SECRET_PATTERNS:
        replacement = r"\1[REDACTED]" if pattern.groups else "[REDACTED]"
        value = pattern.sub(replacement, value)
    return value


def _root_cause(error: BaseException) -> BaseException:
    cause = error
    seen = set()
    while cause.__cause__ is not None and id(cause) not in seen:
        seen.add(id(cause))
        cause = cause.__cause__
    return cause


@router.post(
    "/chat/ask",
    response_model=ChatResponse,
    tags=["chat"],
    summary="Answer a student's question",
    description=(
        "Classify the question independently of retrieval, retrieve teacher notes "
        "for in-scope mathematics, and return discreet citations for any "
        "note-grounded explanation."
    ),
)
async def ask_question(
    request: ChatRequest,
    service: ChatRAGService = Depends(get_chat_service),
    student: AuthenticatedUser = Depends(get_current_user),
    _: None = Depends(require_trusted_origin),
) -> ChatResponse:
    try:
        return await asyncio.to_thread(
            service.ask,
            student_id=student.user_id,
            question=request.question,
            conversation_id=request.conversation_id,
        )
    except ConversationAccessError as error:
        raise HTTPException(
            status_code=404,
            detail="Conversation not found.",
        ) from error
    except ChatModelError as error:
        cause = _root_cause(error)
        safe_message = _sanitize_error_text(str(cause))
        safe_traceback = _sanitize_error_text(
            "".join(traceback.format_exception(error))
        )
        logger.error(
            "Gemini question-answering request failed; cause_type=%s; "
            "cause_message=%s\n%s",
            type(cause).__name__,
            safe_message,
            safe_traceback,
        )
        raise HTTPException(
            status_code=502,
            detail=(
                "Gemini could not complete this request. Please try again; "
                "if the problem continues, contact your teacher."
            ),
        ) from error
    except (GeminiEmbeddingError, ChromaStoreError) as error:
        logger.error("Question-answering service failed")
        raise HTTPException(
            status_code=503,
            detail="The question-answering service is temporarily unavailable.",
        ) from error


@router.get(
    "/chat/conversations",
    response_model=list[ConversationSummary],
    tags=["chat"],
    summary="List the signed-in student's conversations",
)
async def list_conversations(
    student: AuthenticatedUser = Depends(get_current_user),
    store: SQLiteConversationStore = Depends(get_conversation_store),
) -> list[ConversationSummary]:
    conversations = await asyncio.to_thread(
        store.list_conversations,
        student.user_id,
    )
    return [ConversationSummary(**conversation) for conversation in conversations]


@router.get(
    "/chat/conversations/{conversation_id}",
    response_model=ConversationResponse,
    tags=["chat"],
    summary="Get one of the signed-in student's conversations",
)
async def get_conversation(
    conversation_id: UUID,
    student: AuthenticatedUser = Depends(get_current_user),
    store: SQLiteConversationStore = Depends(get_conversation_store),
) -> ConversationResponse:
    try:
        turns = await asyncio.to_thread(
            store.get_conversation,
            student.user_id,
            conversation_id,
        )
    except ConversationAccessError as error:
        raise HTTPException(
            status_code=404,
            detail="Conversation not found.",
        ) from error
    if turns is None:
        raise HTTPException(
            status_code=404,
            detail="Conversation not found.",
        )
    return ConversationResponse(
        conversation_id=conversation_id,
        turns=[
            {
                "question": turn.question,
                "answer": turn.answer,
                "response": turn.response,
            }
            for turn in turns
        ],
    )
