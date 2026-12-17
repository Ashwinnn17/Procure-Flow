# ProcureFlow

ProcureFlow is an IT procurement assistant for equipment requests and employee onboarding. Requesters can describe what they need in chat or use a structured form. The assistant checks internal stock first, proposes eligible purchases within budget, and routes the proposal to an independent reviewer. Revising a request invalidates its approval.
## Video Demo 




https://github.com/user-attachments/assets/ba4c8b2b-c1da-41e8-969e-9332e0604519





## How it works

- **Interface and API.** FastAPI serves the compiled React workspace at `/` and handles sessions, ownership and request actions under `/api`. Streamlit is an optional fallback.
- **Interpretation and policy search.** Gemini interprets requests into structured fields. Elasticsearch combines keyword and vector search using local Sentence Transformers embeddings. Policy answers cite retrieved passages and can abstain when evidence is weak.
- **Planning and review.** Python rules check equipment, supplier eligibility, delivery and budget. LangGraph pauses for human review. PostgreSQL stores requests, audit history and workflow checkpoints so reviews can resume after a restart.
- **Submission.** The backend checks the approved version and revalidates prices, stock and budgets before reserving simulated resources. The model cannot approve or submit a request.

See the [architecture notes](docs/ARCHITECTURE.md) and [request creation and retry guarantees](docs/CREATION_IDEMPOTENCY.md).

## Local setup

The verified configuration uses **PostgreSQL on Windows** and **Elasticsearch and FastAPI in Ubuntu WSL**. Docker is optional.

1. Start the Windows PostgreSQL service and Elasticsearch in WSL. Follow the [Windows setup guide](SETUP_WINDOWS.md) for prerequisites and the [WSL Elasticsearch guide](docs/ELASTICSEARCH_WSL.md) for HTTPS, credentials and the policy index.
2. In WSL, use the project Python environment and run `python -m scripts.check_services` from the repository root. The live configuration also needs a configured Gemini model and API key.
3. Follow the [React build and startup instructions](docs/REACT_FRONTEND.md#build-and-serve-the-compiled-app). Build the frontend before starting FastAPI, then open [ProcureFlow](http://127.0.0.1:8000). FastAPI serves the built assets without a separate Vite process.

For a first run without external services or API keys, the [offline setup](SETUP_WINDOWS.md#2-first-run-without-api-keys-recommended) uses SQLite, local lexical search and a limited rule-based parser with Streamlit.

## Verification

**Offline CI** runs on pushes and pull requests. The [GitHub Actions workflow](.github/workflows/tests.yml) runs backend tests, two offline evaluations, frontend tests, TypeScript checks, a React build and Playwright browser checks. It uses temporary SQLite data, local retrieval and mocked provider integrations. [CI documentation](docs/CI.md) covers isolation, artifacts and local reproduction.

**Live evaluation** runs separately against Gemini, Elasticsearch and isolated PostgreSQL schemas. On 13 December 2026, the four cases previously blocked by Gemini HTTP 503 passed first. The full suite then ran once on `main` at `85f8bed`.

| Saved evidence | Scenarios passed | Logical model calls / cap |
| --- | ---: | ---: |
| [Targeted retry](docs/evaluation/2026-12-13-live-retry.json) | 4/4 | 4/4 |
| [Full live suite](docs/evaluation/2026-12-13-live-full.json) | 30/30 | 34/40 |

Neither run had service or quota blocks, semantic failures or skipped scenarios. Both disposable schemas were removed. Existing application records and checkpoints matched their pre-run fingerprints.

The WSL runner flagged a dirty working tree. All 35 files covered by the evaluation source hash matched the tested commit after line-ending normalization. The [validation report](docs/VALIDATION.md) describes the comparison and earlier results. The full suite includes the four retry cases. These measured regression outcomes on synthetic fixtures do not establish general model accuracy or production readiness.

## Limitations

- Policies, catalogue, suppliers, stock, budgets and submissions are synthetic. No real orders or payments are sent.
- Demo identities are for local use. Production hardening still requires organizational authentication, secure session and secret management, rate limits and operational monitoring.
- Conservative retrieval can decline relevant questions phrased outside the vocabulary of the seven policy documents.
- The PostgreSQL backup archive was readable. A [full restore rehearsal](docs/CREATION_IDEMPOTENCY.md) remains outstanding because the configured role could not create a disposable database.
