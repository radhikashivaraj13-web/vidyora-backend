from functools import lru_cache

from fastapi import HTTPException
from google import genai
from google.genai import types

from app.chat.gemini import GeminiChatClient
from app.chat.memory import SQLiteConversationStore
from app.chat.service import ChatRAGService
from app.config import get_settings
from app.ingestion.dependencies import get_ingestion_pipeline


@lru_cache(maxsize=1)
def get_conversation_store() -> SQLiteConversationStore:
    settings = get_settings(require_gemini_api_key=False)
    return SQLiteConversationStore(settings.auth_database_path)


@lru_cache(maxsize=1)
def get_chat_service() -> ChatRAGService:
    try:
        settings = get_settings()
        if settings.gemini_api_key is None:
            raise ValueError("Missing required setting: GEMINI_API_KEY")
        ingestion_pipeline = get_ingestion_pipeline()
        client = genai.Client(
            api_key=settings.gemini_api_key,
            http_options=types.HttpOptions(timeout=60_000),
        )
        return ChatRAGService(
            chat_client=GeminiChatClient(
                client=client,
                model=settings.gemini_model,
            ),
            embedder=ingestion_pipeline.embedder,
            store=ingestion_pipeline.store,
            conversations=get_conversation_store(),
        )
    except (ValueError, HTTPException) as error:
        raise HTTPException(
            status_code=503,
            detail=(
                "Chat is not configured. Check the Gemini API key and ingestion "
                "storage settings."
            ),
        ) from error
