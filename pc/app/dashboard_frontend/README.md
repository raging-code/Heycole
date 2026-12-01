# Dashboard page (React + Vite)

    npm install      once (needs internet)
    npm run build    writes dist/, which `python -m app.dashboard_backend` serves at http://localhost:8000
    npm run dev      live-edit at http://localhost:5173 (needs the server running on :8000)
    npm test         plain-JS tests for the mini-bot logic and wording; no install needed

Files: `src/api.js` (all server calls), `src/live.js` (live socket), `src/botState.js` (which face to show),
`src/format.js` (wording), `src/hooks.js`, `src/components/`, `src/pages/`. Details: `docs/PART12A.md`.
