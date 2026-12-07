# VIDYORA

**Learn. Explore. Understand.**

VIDYORA is an educational assistant. Teachers manage a shared PDF library;
students ask questions and receive answers grounded in those notes, with
discreet citations when available and natural supplementary explanations.

## Features

- Separate student and teacher workspaces.
- Student and teacher account registration with secure password hashing.
- Persistent, HttpOnly cookie sessions and account-owned conversations.
- PDF ingestion, Gemini embeddings, persistent ChromaDB retrieval, duplicate
  detection, and document management.
- Gemini answers with note citations, mathematical fallback, and polite
  redirection for unrelated questions.

## Run locally

### Backend

In PowerShell, from the repository root:

```powershell
.\venv\Scripts\Activate.ps1
python -m pip install -r .\requirements.txt
python -m uvicorn app.main:app --reload
```

Set `GEMINI_API_KEY` in the local `.env` file. Do not commit `.env` or paste
secrets into commands. The backend defaults to `gemini-3.5-flash-lite`, a
Gemini model verified with the current integration tests. ChromaDB data stays
under `data\chroma_db`; student accounts, sessions, and conversations use
`data\vidyora_auth.sqlite3`.

### Frontend

Open another PowerShell terminal:

```powershell
cd .\frontend
npm install
npm run dev
```

Open the Vite URL shown in the terminal (normally `http://localhost:5173`).
`VITE_API_BASE_URL` can override the default backend address
(`http://localhost:8000`).

## Authentication and deployment

Passwords are hashed with Python's scrypt implementation. The API
returns an opaque session in an HttpOnly cookie; it stores only a SHA-256 hash
of each session token. Student/chat identity is derived from the authenticated
account, not from a client-supplied ID. Conversations are persisted and scoped
to that account.

The teacher/student account type selects a separate dashboard experience. It
does not grant or restrict API permissions. All signed-in accounts can use the
chat and document-management APIs; requests still require a valid session.
Conversations remain scoped to the account that created them.

For production, set `AUTH_COOKIE_SECURE=true` behind HTTPS. If the frontend and
backend are on separate sites, configure `AUTH_COOKIE_SAMESITE=none` together
with secure cookies and set `CORS_ALLOWED_ORIGINS` to the exact trusted
frontend origins. Use durable storage and backups for the SQLite auth database,
ChromaDB, and uploaded PDFs. Add HTTPS termination, request rate limiting,
account recovery, and a production-grade database deployment before exposing
the service publicly. The current role model is for UI selection only and does
not restrict access to API features.

## Tests

```powershell
.\venv\Scripts\python.exe -m unittest discover -s .\tests -v
Push-Location .\frontend
npm.cmd run build
Pop-Location
```

Optional real Gemini checks:

```powershell
$env:RUN_GEMINI_INTEGRATION_TESTS = "1"
.\venv\Scripts\python.exe -m unittest discover -s .\tests -p test_gemini_live.py -v
Remove-Item Env:\RUN_GEMINI_INTEGRATION_TESTS
```

See [docs/api.md](./docs/api.md) for API schemas and
[docs/testing.md](./docs/testing.md) for test coverage.
