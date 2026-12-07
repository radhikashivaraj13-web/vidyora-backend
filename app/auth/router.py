from fastapi import APIRouter, Depends, HTTPException, Request, Response

from app.auth.dependencies import (
    SESSION_COOKIE_NAME,
    get_auth_store,
    get_current_user,
    require_trusted_origin,
)
from app.auth.models import LoginRequest, RegistrationRequest, UserResponse
from app.auth.store import AccountAlreadyExistsError, AuthStore, AuthenticatedUser
from app.config import get_settings

router = APIRouter(prefix="/auth", tags=["authentication"])


def _set_session_cookie(response: Response, *, token: str, max_age: int) -> None:
    settings = get_settings(require_gemini_api_key=False)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=max_age,
        httponly=True,
        secure=settings.auth_cookie_secure,
        samesite=settings.auth_cookie_samesite,
        path="/",
    )


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=201,
    summary="Register an account",
)
def register_account(
    payload: RegistrationRequest,
    response: Response,
    _: None = Depends(require_trusted_origin),
    store: AuthStore = Depends(get_auth_store),
) -> UserResponse:
    try:
        user = store.register_account(
            full_name=payload.full_name,
            email=payload.email,
            password=payload.password,
            role=payload.role,
        )
    except AccountAlreadyExistsError as error:
        raise HTTPException(
            status_code=409,
            detail="An account with this email already exists. Sign in instead.",
        ) from error

    settings = get_settings(require_gemini_api_key=False)
    token, _ = store.create_session(
        user_id=user.user_id,
        max_age=settings.auth_session_max_age,
    )
    _set_session_cookie(
        response,
        token=token,
        max_age=settings.auth_session_max_age,
    )
    return UserResponse.from_user(user)


@router.post("/login", response_model=UserResponse, summary="Sign in")
def login(
    payload: LoginRequest,
    response: Response,
    _: None = Depends(require_trusted_origin),
    store: AuthStore = Depends(get_auth_store),
) -> UserResponse:
    user = store.authenticate(email=payload.email, password=payload.password)
    if user is None:
        raise HTTPException(
            status_code=401,
            detail="Email or password is incorrect.",
        )

    settings = get_settings(require_gemini_api_key=False)
    token, _ = store.create_session(
        user_id=user.user_id,
        max_age=settings.auth_session_max_age,
    )
    _set_session_cookie(
        response,
        token=token,
        max_age=settings.auth_session_max_age,
    )
    return UserResponse.from_user(user)


@router.post("/logout", status_code=204, summary="Sign out")
def logout(
    request: Request,
    response: Response,
    _: None = Depends(require_trusted_origin),
    store: AuthStore = Depends(get_auth_store),
) -> Response:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if token:
        store.revoke_session(token)
    settings = get_settings(require_gemini_api_key=False)
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        secure=settings.auth_cookie_secure,
        httponly=True,
        samesite=settings.auth_cookie_samesite,
    )
    response.status_code = 204
    return response


@router.get("/me", response_model=UserResponse, summary="Get signed-in account")
def get_me(
    user: AuthenticatedUser = Depends(get_current_user),
) -> UserResponse:
    return UserResponse.from_user(user)
