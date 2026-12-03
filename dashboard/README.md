# Tracora dashboard

React 18, Vite 6, and Tailwind CSS 3. The frontend uses the existing FastAPI routes and WebSocket protocol, with no additional runtime dependencies.

Run the repository's `./install.sh` to install the Python services and build the dashboard, then start `tracora serve` and open its printed `http://127.0.0.1:8765/?token=...` link. The backend serves `dashboard/dist` alongside the API and WebSocket routes, with a fallback for SPA routes. The token is saved to this tab's `sessionStorage` and removed from the address bar before requests start. API requests send `Authorization: Bearer <token>`; WebSocket connections use `/ws/dashboard?token=...`. No token is stored in local storage.

For frontend development, run `npm run dev` in this directory and open `http://127.0.0.1:5173/?token=YOUR_DASHBOARD_TOKEN`. Vite proxies `/api` and `/ws` to `127.0.0.1:8765`. Adjust `vite.config.js` if the backend port changes. Serve from `localhost` or `127.0.0.1` to satisfy the backend's dashboard Origin check. Run `npm run build` and restart the backend to serve updated production assets.

- The dashboard loads up to 500 recent sessions and 1,000 recent activities, then applies live updates. Reconnects use exponential backoff and reload snapshots to recover missed events. Token/Origin rejections stop automatic retries; the Reconnect button starts a fresh attempt.
- Select a session, search commands/tools/paths, filter statuses or phases, and switch between the phase board and chronological timeline. Phase selectors send `activity.reassign_phase` envelopes and wait for the backend's `activity.phase_changed` confirmation.
- Expanding an activity fetches its output. Live chunks and fetched chunks are merged by sequence number. A panel displays the latest 200,000 characters. ANSI colors and basic text styles render as React text spans; terminal links, other controls, and control strings are discarded. HTML remains literal text. This is a transcript viewer, not a terminal emulator.
- Workspace settings edit `redaction_patterns` through `PUT /api/settings/redaction_patterns` with a string `value`. An empty string selects built-in patterns; a JSON array replaces them, and `[]` disables redaction. The backend validates Python regular expressions. Saving refreshes open output panels.

Source layout: `src/App.jsx` composes the workspace, `src/components/` contains views, `src/hooks/` manages live data and output, and `src/lib/` contains authentication, formatting, and the ANSI parser.
