# Validation report

Validated in the build environment on 26 November 2026 using Python 3.12 on Linux.

| Check | Result |
|---|---|
| Automated tests | 22 passed |
| Offline evaluation | 15 / 15 fixture scenarios passed |
| Grounded product/price lines in those fixtures | 100% |
| Expected policy passage retrieved in top 4 for policy fixtures | 100% |
| Streamlit application test | Create proposal → switch to approver → approve → submit; catalogue/policies/metrics screens also exercised |
| Actual HTTP service smoke test | Main FastAPI and separate simulated enterprise API started; request, approval and submission completed over localhost HTTP |
| Fresh schema migration | Alembic upgrade succeeded on a clean SQLite database |
| Dependency consistency | pip check passed |
| Python syntax | compileall passed |

The deterministic suite covers ownership isolation, unauthenticated access, approval bypass attempts, stale approval after revision, insufficient budget, unavailable stock, changed supplier price, duplicate submission, unsupported equipment, mixed-role onboarding, status lookup, enterprise outage, model response validation, Elasticsearch request/response contracts and checkpoint recovery across backend lifespans.

Measured offline evaluation details are in `evaluation-demo.json`. These 15 small fixtures exercise the offline parser and synthetic corpus, not live model accuracy or production reliability. The pass percentage must not be presented as an LLM benchmark.

## Not verified live here

- Your local Elasticsearch 9.5.2 and its authentication/TLS configuration.
- The Sentence Transformers model download and actual embedding inference.
- A real Gemini or Groq request and account/model-specific schema support.
- PostgreSQL server execution, including its checkpoint schema and advisory-lock path.
- Docker image build / Compose deployment.
- Windows execution. The launcher explicitly uses a Selector event loop for psycopg compatibility; it still requires a smoke test on your machine.

Elasticsearch and LLM adapters were tested against mocked service responses. The source implements the integrations, but the above live checks require your environment. Start with the documented demo, then run `scripts.check_services`, indexing and live evaluation while enabling each service.
