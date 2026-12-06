# React workspace

The React + TypeScript frontend lives in `frontend/`. It uses the existing FastAPI procurement API and deterministic workflow. Streamlit remains available as a fallback. Company data and submissions are synthetic, not Incedo policies or real supplier orders.

## Install and develop (WSL Ubuntu)

Use Linux Node/npm, not Windows npm. The checked Node version is 26.14.0 and npm is 11.21.3. The frontend requires Node `^22.12.0 || ^24.0.0 || >=26.0.0`, including its test runner. TypeScript is a local dev dependency. Dependency versions are captured in `frontend/package-lock.json`.

Terminal 1, using the existing server `.env` configuration:

```bash
cd /mnt/c/Projects/procureflow
/home/ashwin/venvs/procureflow/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

If port 8000 is already in use, stop the previous ProcureFlow server in its own terminal before restarting. No database migration is needed for this frontend. Do not overwrite `.env`, seed/reset the database, or reindex policies for this migration.

Terminal 2:

```bash
source /home/ashwin/.nvm/nvm.sh
cd /mnt/c/Projects/procureflow/frontend
npm ci
npm run dev
```

Open **http://127.0.0.1:5173**. Vite proxies `/api` to `http://127.0.0.1:8000`, preserving the browser Host for origin validation. No CORS configuration or frontend API secrets are needed. Keep host spelling consistent; do not alternate `localhost` and `127.0.0.1` within a session.

## Exact Windows PowerShell equivalents

Run these in separate PowerShell terminals. WSL runs all frontend commands with Linux Node:

```powershell
wsl bash -lc 'cd /mnt/c/Projects/procureflow && /home/ashwin/venvs/procureflow/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000'
```

```powershell
wsl bash -lc 'source /home/ashwin/.nvm/nvm.sh && cd /mnt/c/Projects/procureflow/frontend && npm ci && npm run dev'
```

Windows browsers can use the same URL with mirrored WSL networking. Docker and disabling Smart App Control are not required.

## Build and serve the compiled app

```bash
source /home/ashwin/.nvm/nvm.sh
cd /mnt/c/Projects/procureflow/frontend
npm ci
npm run build
cd ..
/home/ashwin/venvs/procureflow/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

PowerShell build command:

```powershell
wsl bash -lc 'source /home/ashwin/.nvm/nvm.sh && cd /mnt/c/Projects/procureflow/frontend && npm ci && npm run build'
```

Restart FastAPI **after building**: it mounts `frontend/dist/assets` at startup, serves the built HTML at `/`, and keeps `/api` and `/docs`. Open **http://127.0.0.1:8000**. This does not require a Vite server. Deploy the `frontend/dist/` directory alongside the Python application to use this serving path. The app uses in-memory navigation, so no catch-all route is needed. Missing API paths retain their normal 404 behavior. Without a build, `/` redirects to `/docs`.

This is a compiled serving path, not a claim of production readiness. No public deployment has been made.

## Authentication boundaries

- `/api/config` returns public account metadata in demo mode, never account tokens. Streamlit now resolves its tokens inside its Python server process. Existing bearer API clients retain the same authentication contract.
- React uses `/api/session` to select a clearly labelled demo account. The server sets an opaque random session cookie, HttpOnly, SameSite=Strict, scoped to `/api`, and Secure over HTTPS. HTTP is supported only for local demo use. No tokens or credentials are placed in browser storage or `VITE_*` variables.
- State-changing cookie requests require the exact same Origin and the per-session CSRF header. Login itself requires same-origin validation. Session rotation invalidates the old session; sign-out revokes it; sessions expire after one hour and server restart revokes all sessions.
- Sessions are kept in a bounded single-process store. Use one worker. Multi-worker/distributed sessions and an organizational identity provider are future work.
- **Production browser login is deliberately disabled.** `APP_MODE=production` never enables arbitrary demo identity selection, including sessions created earlier in demo mode. Use existing authenticated API clients until real browser identity-provider login is implemented. Production tokens remain server-side and are not a browser login workaround.
- Ownership, role separation, approval invalidation, and version guards remain in the backend. React visibility does not authorize operations.

## Conversations and recovery

Requests & approvals supports clicking anywhere in a request row to select it; the reference button remains keyboard accessible. The selected row is highlighted.

The original independent reviewer can use **Undo approval** or **Undo rejection** before submission. `POST /api/requests/{rid}/undo-decision` accepts `{ "version": N }` and returns the updated request. The backend serializes this change against submission/revision, clears the reviewer and approval, increments the version, and returns the same proposal to `pending_approval`. Old-version decisions, submissions, and repeated undo calls fail with 409. The new version gets a fresh approval checkpoint when next reviewed, including after a restart. Submitted requests cannot be undone. This is a backend workflow addition, not just a visual change; no database migration is required.

Undo records an audit event and adds history/trace entries. React's shared request component shows the updated status/version and actions in both request details and Assistant; JSON downloads use the current record. Activity displays the audit event when opened. Streamlit has the same undo controls. Undo does not change quantities, prices, stock, budget or chat-run metrics. Other browser sessions must reload to see changes; stale operations remain protected by backend version checks.

Conversations are tab-memory state and disappear on sign-out/reload. Saved requests, history, versions, activity, and approvals persist in the backend. There is no invented server conversation endpoint: React assigns local conversation IDs, retains request IDs, and forwards unresolved clarification context within the existing 4,000-character chat contract. For long clarification exchanges, use the structured form. Gemini and retrieval configuration are unchanged.

Navigation generations prevent old responses from replacing a newly selected conversation/request. Mutations are never automatically retried. Buttons are disabled while a mutation runs. After a timeout, network failure, or server error with an uncertain write outcome, the user must fetch current status before another mutation. A new-request timeout has no known ID, so reconciliation loads the request list. A timed-out server operation may still finish after that read; check the list carefully before creating again. End-to-end idempotency for creation is not available in the existing API.

HTTP 409 triggers a canonical request refresh and asks the user to review the latest version. Session expiry clears private in-memory view data. Error messages cover validation, permissions, service errors, and timeouts. React escapes model/user text; there is no HTML injection rendering.

## Verification commands

```bash
source /home/ashwin/.nvm/nvm.sh
cd /mnt/c/Projects/procureflow/frontend
npm run check
npm test
npm run build
npm audit
npx playwright install chromium
npx playwright test
cd ..
/home/ashwin/venvs/procureflow/bin/python -m pytest -q
```

The browser test starts its own backend at port 18000 with a temporary SQLite database, explicit demo interpretation and local retrieval. It serves the compiled React assets, exercises the workflow, and writes desktop/mobile screenshots to `test-results/`. It never runs mutations against the configured PostgreSQL database. Mocked UI tests cover clarification context, exact revision IDs/versions, stale-version refresh, late responses, mixed-role structured input, repeated click protection, and uncertain-write reconciliation.

The browser suite also starts Vite on port 15173 with a test-only `PF_API_PROXY_TARGET=http://127.0.0.1:18000` to check proxy login and CSRF. This variable configures the Node development server; it is not bundled into browser code. On a minimal Ubuntu installation, run `npx playwright install-deps chromium` with sudo access if Chromium reports missing system libraries. No Windows security settings need changing.

Read-only checks for the configured live environment:

```bash
cd /mnt/c/Projects/procureflow
/home/ashwin/venvs/procureflow/bin/python -m scripts.frontend_readonly_smoke
/home/ashwin/venvs/procureflow/bin/python -m scripts.frontend_readonly_smoke --database-only
```

The first uses authenticated GET requests only. The second explicitly starts a PostgreSQL read-only transaction. Both verify that `PR-2A76BE48` is submitted at version 1. Neither calls interpretation or changes retrieval mode.

Streamlit fallback, in another terminal:

```bash
cd /mnt/c/Projects/procureflow
/home/ashwin/venvs/procureflow/bin/python -m streamlit run ui.py --server.address 127.0.0.1 --server.port 8501
```

Open http://127.0.0.1:8501. The backend must also be running.

## Migration verification recorded 2 December 2026

- Linux Node 26.14.0 / npm 11.21.3; dependency engine requirements checked before installation.
- TypeScript check and Vite production build passed.
- 10 Vitest tests passed; 2 Chromium browser tests passed, including desktop/mobile screenshots and real isolated FastAPI workflow operations.
- 25 Python tests passed, including session/CSRF/expiry/production-mode guards, workflow ownership and versions, and the existing Streamlit fallback test. There were 17 upstream LangSmith deprecation warnings.
- `npm audit`: zero vulnerabilities after upgrading the test runner. A compiled-bundle check found no matching configured server secret values.
- PostgreSQL read-only transaction confirmed `PR-2A76BE48`, submitted, version 1. No existing request was approved, revised, submitted, or deleted.
- Live HTTP smoke testing could not run: port 8000 refused connections from both WSL and Windows during verification. The new frontend was verified against the isolated backend; configured live Gemini/Elasticsearch behavior was not re-tested or silently replaced.
- No `.git` repository metadata was present, so no Git status/diff or commit was possible. The npm lockfile is included on disk.
- Screenshots: `test-results/react-desktop.png` and `test-results/react-mobile.png`. Temporary test servers stop when Playwright exits. Start the configured backend with the commands above to use the built app.
