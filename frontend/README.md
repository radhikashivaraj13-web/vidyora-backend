# VIDYORA frontend

**Learn. Explore. Understand.**

## Run locally

1. Start the FastAPI backend from the repository root:

   ```powershell
   .\venv\Scripts\Activate.ps1
   python -m uvicorn app.main:app --reload
   ```

2. In another terminal, start the React/Vite frontend:

   ```powershell
   cd .\frontend
   npm install
   npm run dev
   ```

3. Open the Vite URL shown in the terminal (normally `http://localhost:5173`).

The frontend calls `http://localhost:8000` by default. Override this with
`VITE_API_BASE_URL` when using a different backend. Student sign-in and
registration use the backend's HttpOnly session cookie. Select Teacher or
Student to open the corresponding dashboard. The role changes the UI only;
both signed-in account types have the same API access.
