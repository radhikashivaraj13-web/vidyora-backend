from functools import lru_cache

from fastapi import Depends, HTTPException, Request

from app.auth.store import AuthStore, AuthenticatedUser
from app.config import get_settings

SESSION_COOKIE_NAME = "vidyora_session"


@lru_cache(maxsize=1)
def get_auth_store() -> AuthStore:
    settings = get_settings(require_gemini_api_key=False)
    return AuthStore(settings.auth_database_path)


def require_trusted_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    if origin is None:
        return
    settings = get_settings(require_gemini_api_key=False)
    if origin not in settings.cors_allowed_origins:
        raise HTTPException(
            status_code=403,
            detail="This request origin is not allowed.",
        )


def get_current_user(
    request: Request,
    store: AuthStore = Depends(get_auth_store),
) -> AuthenticatedUser:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        raise HTTPException(
            status_code=401,
            detail="Please sign in to continue.",
        )
    user = store.get_session_user(token)
    if user is None:
        raise HTTPException(
            status_code=401,
            detail="Your session has expired. Please sign in again.",
        )
    return user


