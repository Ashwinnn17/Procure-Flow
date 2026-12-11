# ProcureFlow — IT Procurement Assistant

**React workspace:** see [React installation, startup, security and verification](docs/REACT_FRONTEND.md). The compiled frontend is served by FastAPI at `/`; Streamlit remains available as a fallback.

An Incedo mini-project implementation using Python, FastAPI, Streamlit, LangGraph, SQLAlchemy/Alembic, PostgreSQL and Elasticsearch. All company policies, products, suppliers, inventory and budgets are synthetic; this is not an Incedo system.

**Start with [SETUP_WINDOWS.md](SETUP_WINDOWS.md).** It lists what to install, what must be running, and every command in startup order. No API key is required for the first demo.

## What works

- Equipment procurement across laptops, monitors, keyboards, mice and docks.
- Mixed developer/designer/general onboarding bundles.
- Natural-language request interpretation, policy questions, stock lookup, catalogue comparisons, status lookup and request revisions.
- A structured form for precise creation and full-list revisions without an LLM.
- Reuse available internal inventory before buying; role standards, approved suppliers, delivery duration and two budget checks.
- Persistent requests, ownership checks, independent review, rejection, and version-bound approval.
- A genuine LangGraph interrupt that persists across backend restarts. PostgreSQL stores checkpoints in the full configuration; SQLite does so in demo mode.
- Submission revalidates stock, prices and budgets in a serialized transaction. Duplicate submissions return the existing result without decrementing again.
- Elasticsearch BM25 + dense-vector retrieval with application-side reciprocal rank fusion, source citations, and local CPU embeddings.
- Selectable Gemini/Groq structured-output adapters, bounded retries, timeouts, and failure responses. Model outputs cannot approve or submit purchases.
- JSON response download, audit activity, latency/error counters, automated tests and a repeatable evaluation suite.

## Modes

| Setting | First-run demo | Full local configuration |
|---|---|---|
| Interpreter | Limited rule-based parser, visibly labelled | Gemini or Groq structured-output model |
| Retrieval | Local lexical search | Your Elasticsearch 9.5.2 with local Sentence Transformers |
| Database | SQLite through SQLAlchemy | PostgreSQL through SQLAlchemy |
| LangGraph checkpoints | SQLite file | PostgreSQL |
| Enterprise APIs | In-process simulated HTTP API | Same simulated API, optionally a separate HTTP process |
| Interface | React (Streamlit fallback) | React (Streamlit fallback) |

The demo parser is a testing aid, **not an LLM**. It supports the examples below and basic quantity/budget revisions. Arbitrary phrasing, constraints and complex revisions require model mode or the structured form. Gemini/Groq use the same Pydantic contract; choose a model available in your account with JSON-schema structured-output support. No paid model is silently selected.

## Example demo

1. Use Ashwin (requester). Enter `5 developer laptops within ₹3 lakh`.
2. Fresh seed data provides 3 suitable internal laptops (including the available higher-spec laptop); the other 2 cost INR 96,000 total.
3. Enter `Change quantity to 4` to create version 2. This invalidates previous approval.
4. Switch to Procurement manager. Open Requests & approvals, review and approve version 2.
5. Click Submit approved request. This creates a simulated procurement record and reserves budget and stock, **not a real supplier order**.
6. Refresh or restart: the request persists. A repeated submission does not reserve twice.

Other requests: `Onboard 3 developers and 2 designers within ₹5 lakh`, `10 monitors within ₹1.5 lakh`, `Compare monitors`, `Any spare keyboards in stock?`, `What is the supplier policy?`, `status PR-xxxxxxxx` (use an actual ID).

## Structure

```
app/main.py          FastAPI routes, identity checks, request lifecycle
app/workflow.py      LangGraph planning and durable human review
app/interpreter.py   Offline parser and Gemini/Groq adapters
app/retrieval.py     Elasticsearch hybrid search and embedding adapter
app/procurement.py   Deterministic allocation and policy checks
app/enterprise.py    Simulated enterprise HTTP API and atomic submission
app/tools.py         HTTP tool adapter with timeouts/retries
app/store.py         SQLAlchemy database, seed data and audit persistence
app/models.py        Pydantic contracts
app/auth.py          Server-assigned demo identities or secret-token access
ui.py                Streamlit application
migrations/          Alembic schema migration
scripts/             Indexing, connection checks and evaluation
 data/               Synthetic policy corpus and evaluation fixtures
 tests/              API, provider and retrieval contract tests
```

## Verification

Pushes and pull requests run the offline CI pipeline: backend tests, both evaluations, frontend tests, typecheck/build and isolated Playwright tests. See [docs/CI.md](docs/CI.md) for runtime requirements, isolation, artifacts and local reproduction.

See [docs/VALIDATION.md](docs/VALIDATION.md) for measured results and untested integrations. Run `python -m pytest -q` after installing `requirements-dev.txt`. Run `python -m scripts.evaluate` for an isolated offline evaluation, or `python -m scripts.evaluate --live` after configuring a real model (consumes quota). The small fixture suite is a regression check, not a claim of general model accuracy.

## Engineering boundaries

This is a runnable mini-project baseline, not a certified production deployment. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for workflow design and remaining deployment work. In particular, static bearer-token identities need an organizational identity provider for real users. There is no real purchasing/payment integration, cancellation/refund workflow, automated policy-to-code conversion, vendor quote negotiation or global purchasing optimizer.

Deployment files are provided, but a public deployment has not been performed. The default binds to localhost and exposes clearly labelled demo accounts. Do not expose demo mode publicly.
