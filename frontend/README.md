# Voxturn Frontend (React + Vite)

Separate React app for the Voxturn agent: a **Chat** console (talks to the agentic
`/chat` backend with multi-turn memory) and a **Dashboard** (conversation analytics
+ recent call logs). Client-side logs are forwarded to the backend and written to a
daily-rotating `logs/frontend/` file.

## Run

```bash
cd frontend
npm install
cp .env.example .env   # optional; leave VITE_API_BASE empty to use the dev proxy
npm run dev            # http://localhost:5173
```

The backend must be running on `http://localhost:8000` (the Vite dev server proxies
`/chat`, `/api`, `/orders`, `/audio` to it). For a production build set
`VITE_API_BASE` to the backend URL and run `npm run build`.

## Structure
- `src/api.js` — backend API client (`sendChat`, dashboard, logs, `postLog`).
- `src/logger.js` — console + backend `/api/log` forwarding; captures uncaught errors.
- `src/components/Chat.jsx` — chat UI, holds a per-tab `session_id` for memory.
- `src/components/Dashboard.jsx` — stats, intent breakdown, recent conversations.
