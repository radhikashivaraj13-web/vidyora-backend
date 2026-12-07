from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.auth.router import router as auth_router
from app.config import get_settings
from app.chat.router import router as chat_router
from app.ingestion.router import router as ingestion_router

settings = get_settings(require_gemini_api_key=False)

app = FastAPI(
    title="VIDYORA API",
    description="Backend API for VIDYORA — Learn. Explore. Understand.",
    version="0.1.0",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_allowed_origins),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/", tags=["root"])
async def root() -> dict[str, str]:
    return {"message": "Welcome to the VIDYORA API"}


@app.get("/health", tags=["health"])
async def health() -> dict[str, str]:
    return {"status": "ok"}


app.include_router(auth_router)
app.include_router(ingestion_router)
app.include_router(chat_router)