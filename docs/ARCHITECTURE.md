# Architecture and implementation decisions

## Request flow

Streamlit calls authenticated FastAPI endpoints. The selected interpreter maps a user request to a validated `Intent`. Its action chooses a bounded path: purchase, policy, stock, compare, status or clarification. Only the purchase path can persist a proposal. The LLM does not set prices, manipulate account identity, approve requests or call a write API directly.

The LangGraph planning graph retrieves policy passages, invokes the catalogue/inventory and budget tools, and calculates a proposal in deterministic Python. Inventory is reused first. Eligible supplier stock is allocated in ascending unit-price order, with designer requests handled first. This is a documented allocation heuristic, not a global optimizer. All amounts are integer INR, inclusive of fictional taxes and delivery.

Proposals persist as `needs_information` or `pending_approval`. Ready proposals start a second LangGraph graph, keyed by `request_id:version`, which calls `interrupt()` and writes a checkpoint. The authenticated approver endpoint resumes the graph using `Command(resume=...)`. The review node rechecks role, ownership, current version and status in a DB transaction. Approved or rejected outcomes are replay-safe after checkpoint failures. A missing initial checkpoint can be reconstructed from the durable request after a crash.

Submission is a separate explicit user action after approval. The simulated enterprise service locks a write transaction, validates the approved version, recalculates the allocation using current data, and checks that the approved lines/cost still match. It then reserves budget and stock and marks the request submitted in one commit. A repeated submit for that ID/version returns the same request. PostgreSQL uses an advisory transaction lock to serialize MVP mutations; SQLite uses BEGIN IMMEDIATE. This deliberately favors correctness over high write throughput.

Revisions create a new version and new review thread, discarding prior approval fields. Old review threads cannot approve the new version. Submitted requests are immutable.

## Retrieval and grounded output

Seven small synthetic policy sections are already chunk-sized. The indexing script stores passage text, title, ID, tags and an embedding in a dedicated Elasticsearch index. Sentence Transformers runs locally on CPU. Hybrid retrieval issues a BM25 query and a dense kNN query, then fuses their rankings in Python. This avoids depending on Elasticsearch's licensed RRF retriever. The embedding model name is recorded in index metadata and checked on search.

Policy answers display retrieved source passages instead of asking the model to invent a paraphrase. Proposals show retrieved evidence alongside all enforced policy sections. Prices, quantities, product IDs, totals and supplier eligibility come from validated enterprise data and code, not generated prose. Schema validation does not guarantee that an LLM interpreted a request correctly: the review UI shows extracted requirements and line items, and evaluation should cover more phrasing as the project grows.

Operational policy rules are deliberately implemented in `procurement.py` and `store.py`; the document corpus is evidence and explanation. Editing policy prose alone does not change enforcement. A real policy update must update the corresponding code, tests and indexed passages together. No PDF upload or automatic rule compilation is claimed.

## API routes

- GET `/api/config`, `/health`: public mode info and liveness.
- GET `/api/me`, `/api/catalogue`, `/api/policies`, `/api/budget`: authenticated reference data.
- POST `/api/chat`: interpreted request or read-only query.
- POST `/api/requests`: structured request.
- PUT `/api/requests/{id}?version=N`: full-list structured revision.
- GET `/api/requests`, `/api/requests/{id}`: own requests; approver can review all.
- POST `/api/requests/{id}/decision`: independent approver only.
- POST `/api/requests/{id}/submit`: owner or approver; only the approved version.
- GET `/api/activity`, `/api/metrics`: scoped audit and operational counters.

Interactive OpenAPI docs are served at `/docs`. The optional enterprise service exposes `/catalogue`, `/budget/{department}` and `/submit/{id}`, protected by a separate service token.

## Persistence and failure handling

SQLAlchemy supports PostgreSQL for the full configuration and SQLite for development/tests. Alembic owns application schema migration. LangGraph's saver owns its checkpoint tables. Seed data is insert-if-absent. Requests and audit records remain after restart. Enterprise tool calls have bounded retries and timeouts. Submission retries are idempotent; ambiguous network outcomes can be reconciled by retrying or reading request status. A failed model call or retrieval does not silently fall back to an unlabelled demo answer.

## Deployment boundaries and next work

The package is deployable as a local service, but production hardening remains:

- Replace static bearer-token accounts with OIDC/SSO and organizational role/department provisioning.
- Add gateway rate limits, HTTPS, centralized secrets, monitoring, backups and retention policies.
- Add pagination and database row-level concurrency design before large deployments; requests currently load all accessible records and writes are serialized.
- Version policy rules and evidence more formally; add larger held-out evaluations and real provider tests.
- Add real supplier/ERP adapters and a separately designed cancellation/release lifecycle.
- Add durable jobs for long-running model work; current calls are bounded synchronous request/response operations.
- Validate Docker and PostgreSQL/Elasticsearch combinations on the target machine. Those live services were unavailable in the build environment.

The LLM provider is configurable; no API key, model weights, package environment or local database is included in the ZIP. Only synthetic seed inputs and source are included.
