# Windows setup — read this before running anything

Use PowerShell in the extracted `procureflow` folder, the one containing `ui.py`, `requirements.txt` and this file. Do not run from inside the ZIP. Use a short path such as `C:\Projects\procureflow` to avoid long Windows package paths.

## 1. What to install

| Tool | Required when? | Must be running? |
|---|---|---|
| Python 3.12, 64-bit | Both modes | Python starts the app processes |
| A browser | Both modes | Yes, to open Streamlit |
| VS Code | Optional editor | No |
| Git | Optional version control | No |
| PostgreSQL 17 | Full database mode | Yes, on port 5432; Docker Compose can provide it |
| Docker Desktop with Compose | Only if using the provided PostgreSQL container or full containers | Yes, with the engine started |
| Existing Elasticsearch 9.5.2 | Elasticsearch retrieval mode | Yes, usually on port 9200 |
| Kibana | Optional administration | No |
| Gemini or Groq account and API key | LLM mode only | Internet/API access required; no desktop app needed |
| Sentence Transformers/PyTorch | Elasticsearch vector mode | Python libraries, not separate services |

Install Python from https://www.python.org/downloads/ and enable the Python launcher. Check `py -3.12 --version`. You do not need Node.js, npm, ChromaDB, Redis, a local LLM or a GPU.

## 2. First run without API keys (recommended)

Only Python and a browser are needed. PostgreSQL and Elasticsearch may remain stopped for this check. This mode uses SQLite, lexical policy search and a limited demo parser.

```powershell
cd C:\Projects\procureflow
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m scripts.check_services
```

Use `Copy-Item` only on first setup; do not overwrite a configured `.env`. Explicit `.venv` executable paths mean you do not need to change PowerShell execution policy or activate the environment.

Terminal 1 — keep the backend running:

```powershell
.\.venv\Scripts\python.exe -m scripts.run_backend
```

Terminal 2 — open another PowerShell in the same folder:

```powershell
.\.venv\Scripts\python.exe -m streamlit run ui.py --server.address 127.0.0.1 --server.port 8501 --browser.gatherUsageStats false
```

Open http://localhost:8501. API documentation is at http://localhost:8000/docs and the backend health check at http://localhost:8000/health. Stop each process with Ctrl+C.

Use `5 developer laptops within ₹3 lakh`. Switch to Procurement manager for approval, then submit the approved version. No actual purchases occur. Changes are persisted, so later results can differ as inventory is reserved.

## 3. Enable PostgreSQL

Stop the backend first. Either use an existing PostgreSQL server and create a dedicated database/user, or start Docker Desktop and run:

```powershell
docker compose up -d db
docker compose ps db
```

The supplied container creates a dedicated `procureflow` database, username `procureflow`, local-development password `procureflow_local`, and a named volume. If port 5432 is occupied, use your existing server or change the compose host port and URL together. Do not delete an existing database.

Edit the existing `DATABASE_URL` line in `.env` to:

```dotenv
DATABASE_URL=postgresql+psycopg://procureflow:procureflow_local@localhost:5432/procureflow
```

Then run:

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m scripts.check_services
```

Restart FastAPI. It seeds synthetic data without overwriting existing records and initializes LangGraph's checkpoint tables. Switching from SQLite starts a separate dataset; this does not copy previous requests. The default database password is for local development only.

## 4. Connect your local Elasticsearch 9.5.2

Keep Elasticsearch running. Install the CPU embedding dependencies (one-time, potentially a large download):

```powershell
.\.venv\Scripts\python.exe -m pip install torch --index-url https://download.pytorch.org/whl/cpu
.\.venv\Scripts\python.exe -m pip install -r requirements-embeddings.txt
```

Edit `.env` (replace values, do not add duplicate active keys):

```dotenv
RETRIEVAL_MODE=elasticsearch
ELASTICSEARCH_URL=http://localhost:9200
ELASTICSEARCH_INDEX=procureflow-policies-v1
EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2
```

For a secured installation, use your actual HTTPS URL, username/password OR encoded API key, and CA certificate path. Example:

```dotenv
ELASTICSEARCH_URL=https://localhost:9200
ELASTICSEARCH_USERNAME=elastic
ELASTICSEARCH_PASSWORD=your-local-password
ELASTICSEARCH_CA_CERT=C:/path/to/elasticsearch/config/certs/http_ca.crt
```

Do not disable certificate verification or change your existing Elasticsearch security settings. Keep credentials in `.env`, never in Git. Elasticsearch API-key auth takes precedence over username/password when both are set.

Index the sample policies:

```powershell
.\.venv\Scripts\python.exe -m scripts.index_policies
.\.venv\Scripts\python.exe -m scripts.check_services
```

The first indexing run downloads the embedding model. Subsequent runs use the cache. This script creates a dedicated index and upserts its policy records; it does not delete any existing index. Your user/key needs permissions to create/read/write that dedicated index. Changing the embedding model requires a new index name and reindexing.

Restart FastAPI after changing `.env`. Local Sentence Transformers runs inside Python; it has no server to start. Elasticsearch mode fails clearly if retrieval is unavailable; it does not silently use demo search.

## 5. Enable the LLM later

You can use the whole request/approval workflow before choosing a provider. When ready, create a key at https://aistudio.google.com/apikey or https://console.groq.com/keys, check its current model availability and quota, then edit `.env`:

```dotenv
LLM_MODE=gemini
LLM_MODEL=your-current-supported-model-id
GEMINI_API_KEY=your-secret-key
```

Or:

```dotenv
LLM_MODE=groq
LLM_MODEL=your-current-supported-model-id
GROQ_API_KEY=your-secret-key
```

Choose a model supporting JSON-schema structured outputs; support varies by model. Free quotas are not guaranteed or unlimited. The service does not enable billing or select a paid fallback. Restart FastAPI. Use only synthetic project data when testing with hosted APIs. Provider adapters were contract-tested with mocked responses; verify a live request using your account.

## 6. Optional: run enterprise tools as a separate API

The default already calls the simulated enterprise FastAPI app through an in-process HTTP transport. To demonstrate network API calls, open Terminal 3:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.enterprise:app --host 127.0.0.1 --port 8001
```

Set `ENTERPRISE_URL=http://127.0.0.1:8001` in `.env` and restart the main backend. Both processes must use the same `.env`, database and enterprise token. Migration must already have completed. The enterprise API is protected by a service token; it is not a real supplier API.

## 7. Startup order on later days

1. Start Docker Desktop if PostgreSQL runs in Docker; run `docker compose up -d db`.
2. Start your Elasticsearch service if `RETRIEVAL_MODE=elasticsearch`.
3. Check internet access if using Gemini/Groq.
4. Run `python -m scripts.check_services` using the `.venv` Python path.
5. Start the enterprise API on 8001 if configured separately.
6. Start FastAPI on 8000.
7. Start Streamlit on 8501 and open the browser.

For the first-run demo, only steps 6 and 7 are needed after initial migration.

## 8. Tests and evaluation

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m scripts.evaluate
```

Tests and the evaluation script use temporary databases and do not modify your application requests. `python -m scripts.evaluate --live` uses the configured model/retrieval and consumes API quota. Results go to `test-results/evaluation.json`.

## 9. Optional full-container startup

Create `.env` first. `docker compose --profile app up --build -d` builds the app, starts PostgreSQL, runs migrations and starts both UI/backend. The Docker build includes CPU embeddings. With the default `.env` it uses offline interpretation and lexical retrieval, but PostgreSQL persistence.

To use host Elasticsearch from containers, set `DOCKER_ELASTICSEARCH_URL` to a URL reachable from Docker, usually `http://host.docker.internal:9200`; container localhost is not your Windows host. For HTTPS, mount the CA certificate into the backend container and use its container path in `ELASTICSEARCH_CA_CERT`; the certificate hostname must match the configured URL. Do not disable TLS checks. Index with `docker compose --profile app exec backend python -m scripts.index_policies` after configuring Elasticsearch. This optional container integration has not been executed in the build environment.

Stop containers with `docker compose --profile app down`. Named database volumes are retained. Avoid `down -v` unless you intentionally want to erase the project's database.

## Troubleshooting

- **No module named ...**: install with the same `.venv\Scripts\python.exe` used to run the app.
- **Database table missing**: run `alembic upgrade head` against the configured database.
- **Backend unreachable**: keep Terminal 1 open; check port 8000 and `BACKEND_URL`.
- **Elasticsearch 401/403**: check credentials and permissions. **TLS error**: check HTTPS URL and CA certificate.
- **Policy retrieval unavailable**: run indexing and check model download/network access.
- **API 429**: quota exhausted; retry later or use the structured form/offline mode.
- **Invalid model response**: verify `LLM_MODEL`, structured-output support and account permissions.
- **Stale stock/budget at submission**: revise the proposal, obtain fresh approval and submit again.
- **Port already in use**: stop the conflicting project process or update ports and corresponding URLs together.
- **PowerShell/psycopg event-loop error**: use `python -m scripts.run_backend`, which explicitly runs an asyncio SelectorEventLoop. Direct uvicorn startup can choose an incompatible Windows event loop for PostgreSQL checkpoints.
