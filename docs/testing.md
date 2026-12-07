# VIDYORA tests

## Offline backend suite

Run the local tests without a live Gemini API request:

```powershell
.\venv\Scripts\python.exe -m unittest discover -s .\tests -v
```

Tests use temporary SQLite databases, generated PDFs, temporary persistent
ChromaDB collections, and mocked Gemini clients. Coverage includes account
registration, sign-in/sign-out, scrypt password hashes, authenticated API
access, conversation persistence and isolation, chat classifications and
citations, document uploads/duplicates/deletion, PDF extraction, and retrieval.
The selected account type controls the dashboard; it does not restrict API
access.

## Optional live Gemini tests

Configure `GEMINI_API_KEY` in the local `.env`, then opt in:

```powershell
$env:RUN_GEMINI_INTEGRATION_TESTS = "1"
.\venv\Scripts\python.exe -m unittest discover -s .\tests -p test_gemini_live.py -v
Remove-Item Env:\RUN_GEMINI_INTEGRATION_TESTS
```

These make real Gemini embedding, classification, and answer-generation
requests. The tutor continuity test runs the five multi-turn examples for
clarification, step-by-step calculation, prime numbers, simpler explanations,
and topic changes. It paces requests to stay within the documented free-tier
rate limit. Do not copy the API key into commands, source files, or chat.

## Frontend build

```powershell
Push-Location .\frontend
npm.cmd run build
Pop-Location
```

The UI is also checked with browser smoke tests at desktop and mobile
viewports. Do not commit generated frontend build output, auth databases, or
uploaded PDFs.
