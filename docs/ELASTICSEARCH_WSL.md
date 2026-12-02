# Elasticsearch HTTPS in Ubuntu WSL

ProcureFlow is a FastAPI application. `app/retrieval.py:es_client()` creates an HTTPX 0.28.1 asynchronous REST client, shared by hybrid retrieval, `scripts/index_policies.py`, and `scripts/check_services.py`. There is no Elasticsearch Python SDK or Node SDK dependency to upgrade. React accesses FastAPI, never Elasticsearch directly. The REST integration uses mapping, document, count, refresh, BM25 `_search` and kNN `_search` APIs.

The previous project `.env` pointed to `http://127.0.0.1:9200` with empty authentication and CA settings. The local configuration now uses:

```dotenv
RETRIEVAL_MODE=elasticsearch
ELASTICSEARCH_URL=https://localhost:9200
ELASTICSEARCH_USERNAME=elastic
ELASTICSEARCH_CA_CERT=~/elasticsearch-dev/elasticsearch-9.5.2/config/certs/http_ca.crt
ELASTICSEARCH_INDEX=procureflow-policies-v1
EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2
```

Other environment settings are preserved. `ELASTICSEARCH_API_KEY`, if set, takes precedence over basic authentication. Keep it empty when using the elastic username/password. CA paths now expand `~` in the WSL user's home directory. TLS hostname and certificate-chain verification remain enabled.

## Credentials and commands

In Ubuntu WSL, use your existing locally stored password through `ELASTICSEARCH_PASSWORD`. If it is not already exported by your local secret setup, enter it without echo or shell-history exposure:

```bash
cd /mnt/c/Projects/procureflow
read -rsp 'Elasticsearch password: ' ELASTICSEARCH_PASSWORD
printf '\n'
export ELASTICSEARCH_PASSWORD
```

Do not paste a literal password into a command, source file, frontend environment variable, or chat. Exported variables take precedence over `.env`. Run these commands in the same shell:

```bash
# Authenticated service, index count and mapping checks (read-only)
/home/ashwin/venvs/procureflow/bin/python -m scripts.check_services

# Application retrieval: real embedding + BM25 and kNN, no writes or LLM call
/home/ashwin/venvs/procureflow/bin/python -c 'import asyncio; from app.store import POLICIES; from app.retrieval import retrieve; result=asyncio.run(retrieve("approved supplier policy")); print([(p["id"], p["title"]) for p in result])'

# Start backend with unchanged Gemini/database configuration
/home/ashwin/venvs/procureflow/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000 (built React app) or http://127.0.0.1:8000/docs. Do not launch another backend if port 8000 is already occupied. Uvicorn loads `.env` through `app/store.py`. Backend startup alone does not validate Elasticsearch; run the explicit service/retrieval checks above.

To independently verify TLS/authentication, curl prompts for the password without putting it on the command line:

```bash
curl --fail --show-error --cacert ~/elasticsearch-dev/elasticsearch-9.5.2/config/certs/http_ca.crt --user elastic https://localhost:9200/
curl --fail --show-error --cacert ~/elasticsearch-dev/elasticsearch-9.5.2/config/certs/http_ca.crt --user elastic https://localhost:9200/procureflow-policies-v1/_count
```

From Windows PowerShell, enter `wsl`, then run the Ubuntu commands above. Both Elasticsearch and Python must run within WSL for these paths and localhost settings.

## Safe restoration if the policy index is missing

Only one index is required: the value of `ELASTICSEARCH_INDEX`. PostgreSQL is authoritative for requests, approvals, budgets, stock, and audit events, but those tables are **not indexed** by this application. The seven synthetic policy documents originate in `data/policies.json` (loaded as `app.store.POLICIES`). No SQL-to-Elasticsearch migration is needed or appropriate.

If the configured index is absent, the existing command creates it and upserts policy documents with stable IDs:

```bash
/home/ashwin/venvs/procureflow/bin/python -m scripts.index_policies
/home/ashwin/venvs/procureflow/bin/python -m scripts.check_services
```

This command writes to Elasticsearch, so inspect the target first. It does not delete an index, but it overwrites matching policy document IDs if the index already exists. To preserve an existing index, use a new name in the current shell and validate it before updating `.env`:

```bash
export ELASTICSEARCH_INDEX=procureflow-policies-wsl-v1
/home/ashwin/venvs/procureflow/bin/python -m scripts.index_policies
/home/ashwin/venvs/procureflow/bin/python -m scripts.check_services
```

The index stores the embedding model in mapping `_meta` and uses indexed dense vectors with cosine similarity. The configured MiniLM model generates 384-dimensional vectors. Keep the same model during restoration; do not mix embeddings from different models. Retrieval merges BM25 and kNN rankings in Python; procurement logic is unchanged. There is no HTTP indexing endpoint: indexing is an explicit CLI operation. The `/api/chat` policy branch calls retrieval, but it also uses the configured LLM and records operational metrics, so direct retrieval is preferable for a read-only connectivity check.

No index was created, deleted, or overwritten as part of the connection configuration changes.

## Verification on 3 December 2026

After the password was added locally to `.env`, authenticated HTTPS checks confirmed Elasticsearch 9.5.2 and green cluster health. The visible index list is empty. `procureflow-policies-v1/_count` and a read-only `_search` returned HTTP 404: the required policy index must be populated before hybrid retrieval can work. Seven source policies are available in `data/policies.json`. No index was created or overwritten. `scripts.check_services` passed database/migration, Elasticsearch-version, and LLM-configuration checks, but correctly exited with failure for the missing index.

FastAPI started successfully with the configured environment on temporary localhost port 18002. GET checks of `/health`, `/api/policies`, and `/api/requests/PR-2A76BE48` all returned 200; the preserved request remained submitted at version 1. The temporary server was stopped after verification. The 26-test backend suite passed before the credential-only update. No live LLM calls or retrieval fallback were used. Successful indexing and BM25/kNN retrieval remain unverified until the missing index is populated.

Official compatibility references: [Elasticsearch Python clients](https://www.elastic.co/docs/reference/elasticsearch/clients/python) lists 9.x clients as compatible with 9.x servers; this project uses HTTPX REST instead. The existing mapping/search approach is documented in [dense vectors](https://www.elastic.co/docs/reference/elasticsearch/mapping-reference/dense-vector) and [kNN search](https://www.elastic.co/docs/solutions/search/vector/knn). No SDK dependency change is needed; actual authenticated REST verification remains required.
