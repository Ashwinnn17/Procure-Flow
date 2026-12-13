# Request creation idempotency

Both `POST /api/requests` and creation-mode `POST /api/chat` accept an `Idempotency-Key` header (1–128 characters, not blank). The identity is `(authenticated user ID, operation, key)`. Structured creation and chat creation have separate operation scopes. The accepted, validated payload (including clarification context for chat) is serialized canonically and hashed. Reusing a key with different accepted fields returns HTTP 409, including after a failed attempt. Object-property order does not affect identity. Clients intentionally starting another operation must use a new key.

The React client sends a UUID for every creation operation, retains it across failures/timeouts in the current conversation, and reuses it for the unchanged retry. A new conversation, a changed payload, or a subsequent operation after success receives a new key. Existing ambiguity reconciliation remains in place; there are no automatic client retries or design changes. Conversation/key state remains in memory for the tab's current React session, like the existing conversation state. A browser reload discards that state; after reload, use the saved request list rather than re-entering an uncertain request as a new operation. API clients needing retries across their own restarts must durably retain their chosen key.

For backward compatibility, callers omitting the header retain the existing non-idempotent creation behavior. Clients requiring safe creation retries must supply it. Version-bound revisions, review decisions, undo and submission retain their existing guards; they are not treated as new creation operations.

## Persistence and crash behavior

`creation_operations` stores the payload hash and successful response. A reservation binds the payload before interpretation/planning, but holds no database lock while external work runs. Concurrent attempts may repeat interpretation and read-only planning; this is not a promise of exactly-once provider calls. A short write transaction rechecks the stored response, then atomically saves the proposal, creation audit event and replay response. Only one attempt commits a proposal. PostgreSQL uses the existing transaction advisory lock; SQLite tests use `BEGIN IMMEDIATE`, with the composite primary key enforcing operation identity.

An unsuccessful attempt leaves a retryable reservation with no successful response. Transaction failures roll back the proposal and audit together. After a crash following commit, retry returns the persisted response without creating another request. If the approval checkpoint was not yet written, the existing decision endpoint recovers that review interrupt. Successful clarification/policy responses on the chat creation route also replay, avoiding reinterpretation into a purchase on retry.

Replay returns the original successful response snapshot, not a new quote or the current workflow state. Fetch the request to see subsequent decisions/revisions. Existing version and status checks reject obsolete actions; replay never reverts approval or submission state. Records have no automatic expiry, so old keys remain bound. Do not delete them while clients may retry.

## Migration and validation

Migration `0002_creation_idempotency.py` adds only the new table. Initially validated only on isolated data, it was subsequently **applied to the existing application database on 10 December 2026 at the user's explicit request**, after validated backups and graceful application shutdown. Alembic revision 0002, the table schema and preservation of every existing application/checkpoint table were verified. There is no startup migration or fallback that silently drops idempotency protection. Downgrading removes replay history and must not be used while old keys remain in use.

The final quiescent backup is `C:\Projects\procureflow\test-results\migration-0002\quiescent-backup.dump` (PostgreSQL custom format, 20,221 bytes). Existing Windows PostgreSQL 18.6 tools created it and successfully listed and decoded the complete archive. An attempted additional restore drill into a fresh disposable database was blocked by the configured role's lack of CREATE DATABASE permission; no temporary database was created and no restore touched the application database. Thus archive readability is validated, but a full restore drill remains unverified. Keep this private, git-ignored backup; restoring it would revert application data to the pre-migration snapshot and must not be done casually over a running database.

The backend was restarted on `127.0.0.1:8000`, serving the updated compiled React assets. GET-only health, authenticated data endpoints, React index/assets and the optional idempotency-header API contract passed. Streamlit and bundled unkeyed clients remain API-compatible; they do not gain retry protection unless they supply a stable key. Fourteen isolated compatibility/idempotency tests passed without live model calls. See `evaluation/2026-12-10-idempotency-migration.json` for maintenance evidence and row-count preservation. The full maintenance snapshots and private backend log are under `test-results/migration-0002/`.

PostgreSQL remains on Windows, accessed using the existing configured URL. Elasticsearch remains in WSL. The validation command below uses a disposable PostgreSQL schema with explicit search-path isolation for application tables and LangGraph checkpoints. It upgrades that schema from 0001 to 0002, verifies existing fixture rows, tests retries in independent Python processes, and removes only its own schema. Interpretation and retrieval are offline; no live model calls are made.

```bash
cd /mnt/c/Projects/procureflow && /home/ashwin/venvs/procureflow/bin/python -m scripts.check_idempotency --allow-create-test-schema --output test-results/idempotency-postgres.json
```

Measured on 10 December 2026:

- Backend: 141/141 tests, including replay, concurrency, changed payloads, user/operation isolation, model and planning failure recovery, atomic rollback, checkpoint recovery and application restart.
- Frontend: 19/19 tests; typecheck and production build passed. Tests cover both creation paths retaining keys after timeout and generating a new key for a new conversation, plus header transport.
- Offline browser: 2/2 tests passed against disposable data, including the compiled application workflow.
- Expanded offline evaluation: 25/25 (`evaluation/2026-12-10-idempotency-offline.json`).
- Isolated Windows PostgreSQL migration/process checks: all four checks passed (`evaluation/2026-12-10-idempotency-postgres.json`). Existing application records and checkpoint tables passed the preservation fingerprint; the disposable schema was cleaned up.

Original verification reports remain untouched. `evaluation/2026-12-10-equipment-live-retry-status.json` is a hash-linked addendum marking the four Gemini HTTP 503 cases as **infrastructure-blocked**, with no successful or failed semantic assessment. No additional live model evaluations were performed for this change.
