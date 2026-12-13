# ProcureFlow on Windows and Ubuntu WSL

For an existing installation, follow [Daily startup](#daily-startup). For a fresh checkout, start with [One-time setup](#one-time-setup). The [offline option](#2-first-run-without-api-keys-recommended) needs no API key.

| Component | Where it runs | Purpose |
| --- | --- | --- |
| PostgreSQL 18 | Windows service, port 5432 | Requests, approvals, audit history, inventory, budgets and LangGraph checkpoints |
| Elasticsearch 9.5.2 | Ubuntu WSL, HTTPS on port 9200 | Search over seven synthetic policy documents |
| FastAPI and LangGraph | Ubuntu WSL, port 8000 | Serve React, handle API calls, plan purchases and pause for review |
| React | Windows browser at [127.0.0.1:8000](http://127.0.0.1:8000) | Requester and reviewer workspace |
| Gemini | Hosted API, called by FastAPI | Interpret natural-language requests |

Docker is optional. The usual setup needs no separate React, Streamlit, embedding or enterprise API server. Node.js is needed to build or develop React. FastAPI serves the compiled files from `frontend/dist`.

## Daily startup

These commands assume the existing checkout at `C:\Projects\procureflow`, mounted as `/mnt/c/Projects/procureflow` in Ubuntu. Keep your configured `.env`. Routine startup requires no migration, database reset, policy indexing or dependency reinstall.

### 1. Check PostgreSQL in Windows PowerShell

```powershell
Get-Service -Name postgresql-x64-18
```

If the status is `Stopped`, run `Start-Service -Name postgresql-x64-18` in an administrator PowerShell window. If your installation uses a different service name, find it with `Get-Service -Name '*postgres*'`. You only need the Windows instance for this setup.

### 2. Check Elasticsearch in Ubuntu

Open a PowerShell terminal and enter Ubuntu.

```powershell
wsl -d Ubuntu
```

Check for an existing listener in **Ubuntu Bash**.

```bash
ss -ltn 'sport = :9200'
```

If port 9200 is already listening, proceed to the service check below. Otherwise start the existing Elasticsearch installation as your regular Ubuntu user.

```bash
cd ~/elasticsearch-dev/elasticsearch-9.5.2
./bin/elasticsearch
```

Wait for the node to start and keep this terminal open if you launched Elasticsearch here.

### 3. Check the application connections in a second Ubuntu terminal

Open another PowerShell tab, run `wsl -d Ubuntu`, then use **Ubuntu Bash** for the remaining commands.

```bash
cd /mnt/c/Projects/procureflow
source ~/venvs/procureflow/bin/activate
python -m scripts.check_services
```

Look for database access, Elasticsearch 9.5.2, seven indexed passages, 384-dimensional cosine vectors and a configured model/key. This command reads the requests table and index metadata. It does not call Gemini, check quota, run embedding inference or verify every migration.

If your Elasticsearch password is normally supplied through the shell, enter it privately in this same terminal and repeat the check.

```bash
read -rsp 'Elasticsearch password: ' ELASTICSEARCH_PASSWORD
printf '\n'
export ELASTICSEARCH_PASSWORD
python -m scripts.check_services
```

### 4. Start FastAPI and open React

If an existing ProcureFlow server is already answering on port 8000, use it. Otherwise run this in the activated terminal from step 3.

```bash
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

After startup completes, open **[ProcureFlow](http://127.0.0.1:8000)** in Windows. Use the same host spelling throughout the session. [Health](http://127.0.0.1:8000/health) checks the API and database connection. [API docs](http://127.0.0.1:8000/docs) lists the endpoints.

Keep the backend terminal open. To stop a foreground process you started, press Ctrl+C in its terminal. Restart FastAPI after changing server configuration or rebuilding React. Saved requests and checkpoints persist across restarts. Sign in again after a server restart.

## How the application works

`APP_MODE=demo` enables local demo identities. The interpreter and search settings are independent, so this setup still uses live Gemini and Elasticsearch. Chat can consume provider quota. The structured form supports requests without model interpretation.

FastAPI validates the interpreted fields. Policy search combines keyword and vector results using local CPU embeddings and can abstain when evidence is weak. Elasticsearch contains policy documents. PostgreSQL holds the transactional records.

The planner checks internal inventory before proposing purchases and applies role, supplier, delivery and budget rules. LangGraph saves progress while an independent reviewer decides. Revisions invalidate prior approval. Submission rechecks the approved version, stock, prices and budgets through the in-process enterprise simulator. All enterprise data and submissions are synthetic. No supplier order is sent.

## One-time setup

**Skip this section on the configured machine.** For a new installation, provision a dedicated PostgreSQL database and role on Windows, Ubuntu WSL, Python with venv support, Elasticsearch with HTTPS in Ubuntu, and Linux Node.js/npm. The repository uses Python 3.12 and Node 24 in CI. Use the paths below or substitute your own.

### Python environment and server configuration

From Ubuntu Bash in the checkout, create a Linux virtual environment outside the Windows-mounted directory.

```bash
cd /mnt/c/Projects/procureflow
python3 -m venv ~/venvs/procureflow
source ~/venvs/procureflow/bin/activate
python -m pip install -r requirements.txt
python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
python -m pip install -r requirements-embeddings.txt
cp -n .env.example .env
```

The copy command preserves an existing file. The example defaults to offline mode. For a **new live installation**, edit the existing entries in the project-root `.env`. Replace the database placeholders with your own URL-encoded credentials and database name. The loopback address assumes Windows PostgreSQL is reachable from WSL through localhost, as in the verified setup.

```dotenv
APP_MODE=demo
DATABASE_URL=postgresql+psycopg://USER:PASSWORD@localhost:5432/DATABASE
ENTERPRISE_URL=
LLM_MODE=gemini
LLM_MODEL=gemini-3.1-flash-lite
RETRIEVAL_MODE=elasticsearch
ELASTICSEARCH_URL=https://localhost:9200
ELASTICSEARCH_INDEX=procureflow-policies-v1
ELASTICSEARCH_CA_CERT=~/elasticsearch-dev/elasticsearch-9.5.2/config/certs/http_ca.crt
EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2
```

The model ID above is the one used in the [recorded live evaluation](docs/VALIDATION.md). Verify your account has access. Supply `GEMINI_API_KEY` and either `ELASTICSEARCH_USERNAME` plus `ELASTICSEARCH_PASSWORD` or `ELASTICSEARCH_API_KEY` privately to the backend. The Elasticsearch API key takes precedence. Exported environment variables override `.env`. Keep credentials out of Git and frontend variables.

### Initialize a new database and policy index

Start the services in daily steps 1 and 2. Confirm the database URL targets the **new, empty application database** before initializing its schema from the activated WSL environment.

```bash
python -m alembic upgrade head
```

For a **new, absent policy index** only, confirm the target and run the following command. It can download the embedding model and writes policy documents by stable ID. Running it against an existing index can overwrite matching documents. See the [Elasticsearch guide](docs/ELASTICSEARCH_WSL.md) for TLS and restoration details.

```bash
python -m scripts.index_policies
```

FastAPI initializes missing synthetic inventory and budgets and sets up the LangGraph checkpoint tables on startup. Existing database upgrades are separate maintenance work. See the [migration and backup notes](docs/CREATION_IDEMPOTENCY.md).

### Build or refresh React

Use Linux Node/npm in WSL. If Node is installed through nvm, load it with `source ~/.nvm/nvm.sh` first.

```bash
cd /mnt/c/Projects/procureflow/frontend
npm ci
npm run build
cd ..
```

Return to daily step 3, then start or restart FastAPI. For frontend development with live updates, use [Vite on port 5173](docs/REACT_FRONTEND.md#install-and-develop-wsl-ubuntu) alongside FastAPI. The normal browser URL remains on port 8000 for the compiled build.

<a name="2-first-run-without-api-keys-recommended"></a>

## Optional offline setup without API keys

Use this alternative for an offline first run. It uses a limited rule-based parser, lexical search, separate SQLite files and the Streamlit fallback. Use a fresh PowerShell window with port 8000 free. These settings apply only to that window and its child processes. They bypass the configured `.env`.

```powershell
Set-Location C:\Projects\procureflow
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:PYTHON_DOTENV_DISABLED = '1'
$env:APP_MODE = 'demo'
$env:LLM_MODE = 'demo'
$env:RETRIEVAL_MODE = 'local'
$env:ENTERPRISE_URL = ''
$env:DATABASE_URL = 'sqlite:///./data/offline-demo.sqlite3'
$env:CHECKPOINT_PATH = './data/offline-demo-checkpoints.sqlite3'
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m scripts.run_backend
```

The migration above initializes only the selected offline SQLite database. On later offline starts, repeat the directory and environment settings and start the backend. In a second Windows PowerShell terminal, start Streamlit.

```powershell
Set-Location C:\Projects\procureflow
$env:PYTHON_DOTENV_DISABLED = '1'
$env:APP_MODE = 'demo'
$env:BACKEND_URL = 'http://127.0.0.1:8000'
.\.venv\Scripts\python.exe -m streamlit run ui.py --server.address 127.0.0.1 --server.port 8501 --browser.gatherUsageStats false
```

Open [Streamlit](http://127.0.0.1:8501). Close both PowerShell sessions when finished.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Database connection fails | Confirm the Windows service, WSL access to the configured host and port, database name and credentials. A connection error alone does not mean the schema needs upgrading. |
| Elasticsearch returns 401/403 or a TLS error | Check authentication, index permissions and the Ubuntu CA path. Keep certificate verification enabled. |
| Browser opens API docs instead of React | Check for `frontend/dist/index.html`. Build React in WSL, then restart FastAPI so it mounts the assets. |
| Port 8000 is occupied | Check the health endpoint and the original terminal before starting another server. |
| Gemini returns 429 or 503 | Check quota or service availability. Use the structured form for procurement requests while the provider is unavailable. |
| Browser session expires | Sign in again and reopen saved requests. Unsaved conversation history lives in browser memory. |

[Offline CI](docs/CI.md) and [live evaluation evidence](docs/VALIDATION.md) are separate from application startup. Neither is a daily setup step.
