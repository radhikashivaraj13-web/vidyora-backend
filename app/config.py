from dataclasses import dataclass
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Settings:
    gemini_api_key: str | None
    gemini_model: str
    gemini_embedding_model: str
    supabase_url: str | None
    supabase_key: str | None
    chunk_size: int
    chunk_overlap: int
    embedding_batch_size: int
    chroma_path: Path
    chroma_collection: str
    cors_allowed_origins: tuple[str, ...]
    auth_database_path: Path
    auth_cookie_secure: bool
    auth_cookie_samesite: str
    auth_session_max_age: int


def _integer_setting(name: str, default: int) -> int:
    value = os.getenv(name, str(default)).strip()
    try:
        return int(value)
    except ValueError as error:
        raise ValueError(f"{name} must be an integer") from error


def get_settings(*, require_gemini_api_key: bool = True) -> Settings:
    gemini_api_key = os.getenv("GEMINI_API_KEY", "").strip() or None
    if require_gemini_api_key and gemini_api_key is None:
        raise ValueError("Missing required setting: GEMINI_API_KEY")

    supabase_url = os.getenv("SUPABASE_URL", "").strip() or None
    supabase_key = os.getenv("SUPABASE_KEY", "").strip() or None
    if (supabase_url is None) != (supabase_key is None):
        raise ValueError("SUPABASE_URL and SUPABASE_KEY must be configured together")

    chunk_size = _integer_setting("CHUNK_SIZE", 700)
    chunk_overlap = _integer_setting("CHUNK_OVERLAP", 100)
    embedding_batch_size = _integer_setting("EMBEDDING_BATCH_SIZE", 32)
    if chunk_size <= 0 or chunk_overlap < 0 or chunk_overlap >= chunk_size:
        raise ValueError("CHUNK_SIZE must be positive and greater than CHUNK_OVERLAP")
    if not 1 <= embedding_batch_size <= 100:
        raise ValueError("EMBEDDING_BATCH_SIZE must be between 1 and 100")

    configured_chroma_path = Path(
        os.getenv("CHROMA_PATH", "").strip()
        or str(PROJECT_ROOT / "data" / "chroma_db")
    ).expanduser()
    chroma_path = (
        configured_chroma_path
        if configured_chroma_path.is_absolute()
        else PROJECT_ROOT / configured_chroma_path
    ).resolve()
    chroma_collection = (
        os.getenv("CHROMA_COLLECTION", "teacher_documents").strip()
        or "teacher_documents"
    )
    configured_auth_database_path = Path(
        os.getenv("AUTH_DATABASE_PATH", "").strip()
        or str(PROJECT_ROOT / "data" / "vidyora_auth.sqlite3")
    ).expanduser()
    auth_database_path = (
        configured_auth_database_path
        if configured_auth_database_path.is_absolute()
        else PROJECT_ROOT / configured_auth_database_path
    ).resolve()
    auth_cookie_secure = os.getenv("AUTH_COOKIE_SECURE", "false").strip().lower()
    if auth_cookie_secure not in {"true", "false"}:
        raise ValueError("AUTH_COOKIE_SECURE must be true or false")
    cookie_samesite = os.getenv("AUTH_COOKIE_SAMESITE", "lax").strip().lower()
    if cookie_samesite not in {"lax", "strict", "none"}:
        raise ValueError("AUTH_COOKIE_SAMESITE must be lax, strict, or none")
    auth_cookie_secure_enabled = auth_cookie_secure == "true"
    if cookie_samesite == "none" and not auth_cookie_secure_enabled:
        raise ValueError("AUTH_COOKIE_SAMESITE=none requires AUTH_COOKIE_SECURE=true")
    auth_session_max_age = _integer_setting("AUTH_SESSION_MAX_AGE", 604800)
    if not 300 <= auth_session_max_age <= 2_592_000:
        raise ValueError("AUTH_SESSION_MAX_AGE must be between 300 and 2592000 seconds")
    cors_allowed_origins = tuple(
        origin.strip()
        for origin in os.getenv(
            "CORS_ALLOWED_ORIGINS",
            "http://localhost:5173,http://127.0.0.1:5173",
        ).split(",")
        if origin.strip()
    )

    return Settings(
        gemini_api_key=gemini_api_key,
        gemini_model=os.getenv("GEMINI_MODEL", "").strip() or "gemini-3.5-flash-lite",
        gemini_embedding_model=(
            os.getenv("GEMINI_EMBEDDING_MODEL", "").strip() or "gemini-embedding-001"
        ),
        supabase_url=supabase_url,
        supabase_key=supabase_key,
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        embedding_batch_size=embedding_batch_size,
        chroma_path=chroma_path,
        chroma_collection=chroma_collection,
        cors_allowed_origins=cors_allowed_origins,
        auth_database_path=auth_database_path,
        auth_cookie_secure=auth_cookie_secure_enabled,
        auth_cookie_samesite=cookie_samesite,
        auth_session_max_age=auth_session_max_age,
    )