# VIDYORA API

The FastAPI API is documented interactively at `/docs`.

## Accounts and sessions

### Register an account

`POST /auth/register`

```json
{
  "full_name": "A Student",
  "email": "student@example.com",
  "password": "a-long-passphrase",
  "confirm_password": "a-long-passphrase",
  "role": "student"
}
```

Passwords must contain 12–128 characters. Email addresses are normalized to
lowercase. `role` may be `student` or `teacher` and defaults to `student`.
Successful registration returns the public account fields and sets an HttpOnly
`vidyora_session` cookie. Both account types can use all authenticated API
features; role is used only to select a frontend dashboard. Registration
creates the account directly.

### Sign in

`POST /auth/login`

```json
{
  "email": "student@example.com",
  "password": "a-long-passphrase"
}
```

The response contains the public account shape and sets a new session cookie.
Invalid email/password combinations return `401` with a generic error message.
Duplicate registration returns `409`.

### Current account and sign out

- `GET /auth/me` returns the signed-in account; otherwise `401`.
- `POST /auth/logout` revokes the current session, clears the cookie, and
  returns `204`.

Passwords use scrypt. The cookie is HttpOnly, SameSite-configured, and
Secure-configurable. The API stores only a SHA-256 hash of the random session
token. Sessions expire after the configured `AUTH_SESSION_MAX_AGE`.

### Teacher provisioning

The optional `python -m app.auth.provision_teacher` command remains available
for administrators who need to create a teacher account directly. It is not
required; teachers may register through `/auth/register`.

## Learning documents

All document endpoints require a valid signed-in session. Both dashboard types
have the same document access.

### List uploaded documents

`GET /documents`

Returns an array with `document_id`, `original_filename`, `page_count`, and
`chunk_count`.

### Upload and ingest a PDF

`POST /documents/upload`

Send `multipart/form-data`:

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `file` | PDF file | Yes | Must have a `.pdf` filename and be at most 10 MiB. |
| `class` | String | No | Optional legacy metadata; existing default scope is used when omitted. |
| `subject` | String | No | Optional legacy metadata; existing default scope is used when omitted. |
| `chapter` | String | No | Optional legacy metadata; existing default scope is used when omitted. |

The backend extracts page text, chunks it, generates Gemini
`RETRIEVAL_DOCUMENT` embeddings, and stores chunks in persistent ChromaDB.
Uploaded PDFs are stored in the local uploads directory. An identical upload
with the same filename and metadata returns `200 OK` with
`upload_status: "duplicate"` and reuses the saved embeddings.

New document response (`201 Created`):

```json
{
  "original_filename": "algebra.pdf",
  "upload_status": "uploaded",
  "document_id": "UUID",
  "page_count": 4,
  "extracted_characters": 8200,
  "generated_chunks": 14,
  "stored_embeddings": 14
}
```

### Delete an ingested document

`DELETE /documents/{document_id}`

Deletes its ChromaDB records and stored PDF. Returns `404` for an unknown ID.

## Chat and conversations

Chat endpoints require an authenticated account. The server derives the
conversation owner from the session cookie; clients must not send a
`student_id`.

### Ask a question

`POST /chat/ask`

```json
{
  "question": "What are square numbers?",
  "conversation_id": null
}
```

`conversation_id` is optional; omit or set it to `null` to start a conversation.
Successful responses contain the answer, question category, conversation ID,
sources and page numbers when supported by retrieved notes, answer source, and
retrieval status. The answer itself is conversational and does not announce
its source. `answer_source` is `uploaded_notes`,
`general_mathematical_knowledge`, `mixed`, or `none`. Empty retrieval does not
make a mathematical question unrelated; the tutor can answer naturally from
general mathematical knowledge.

### List and restore conversations

- `GET /chat/conversations` lists the signed-in account's conversations.
- `GET /chat/conversations/{conversation_id}` returns turns for a conversation
  owned by that account.

Conversations are stored in the auth SQLite database and scoped to the
authenticated account. The backend loads the latest eight turns for both
classification and answer generation. Contextual follow-ups inherit the prior
topic and include the previous question and explanation in the retrieval query;
an explicit new topic is classified and retrieved independently. Attempts to
access another account's conversation return `404`.

## Configuration and status

- `GET /` returns the VIDYORA API welcome message.
- `GET /health` returns the service health status.
- `CORS_ALLOWED_ORIGINS` is a comma-separated list; its default allows
  `http://localhost:5173` and `http://127.0.0.1:5173`.
- `AUTH_DATABASE_PATH` selects the SQLite database for accounts, sessions, and
  conversations. Default: `data/vidyora_auth.sqlite3`.
- `AUTH_COOKIE_SECURE` defaults to `false` for local development; set to
  `true` behind HTTPS.
- `AUTH_COOKIE_SAMESITE` accepts `lax`, `strict`, or `none`. `none` requires
  secure cookies.
- `AUTH_SESSION_MAX_AGE` is in seconds; default: 604800 (7 days).

Invalid input returns `422`; unauthenticated requests return `401`; requests
from an untrusted browser origin return `403`; Gemini generation failures
return `502`.
