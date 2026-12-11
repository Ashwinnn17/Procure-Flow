# Peripheral evidence retrieval — 10 December 2026

Status: implementation, offline checks and real Elasticsearch verification complete. Services were initially stopped; the user subsequently started them. Targeted live verification was attempted but is blocked by Gemini HTTP 503 responses, as recorded below.

The original `test-results/full-live-after-relevance.json` is preserved. It reports 29/30 scenarios passing, no quota blocks, and only `live-zero` failing. Its actual planning queries were `general keyboard role standards` (limit 2) and `supplier budget approval inventory delivery` (limit 4). Final passages were POL-002, POL-005, POL-007 and POL-004; extraction, total and product/price checks passed.

The planner incorrectly applied laptop role-standard terminology to every equipment category. Real Elasticsearch measurements confirm POL-006 cosine 0.287866 for the keyboard query and 0.261930 for the governance query. Both are below the unchanged 0.32 floor, although the vocabulary coverage gate passes. For the keyboard query, POL-006 is BM25 rank 2 (score 2.6465743), behind POL-002 (4.314749). The gated vector search returns only POL-002 (cosine 0.416419). Fusion excludes the BM25-only POL-006; deduplication and the final four-citation cap therefore never see it. The governance query also excludes POL-006 at vector eligibility (BM25 rank 5, score 0.7711555). This is query construction bias, not a citation-limit or deduplication bug.

For the revised keyboard-scope query, POL-006 is rank 1 in BM25 (5.10472) and vectors (cosine 0.588656), yielding RRF 0.0327869. Its final planner citations are POL-006, POL-005, POL-007, POL-004. Mixed laptop/keyboard requests retain POL-002 and POL-006 after deduplication and the four-citation cap. See `2026-12-10-equipment-indexed-trace.json` for raw and gated candidates/scores and `2026-12-10-equipment-relevance.json` for actual final planner citations. The diagnostic trace intentionally includes the two old queries that still miss POL-006; its failing aggregate reproduces the old query defect, rather than indicating a failure of the revised planner.

The planner now queries role standards only for laptops and equipment scope for peripheral categories. Mixed requests retrieve both facets separately and round-robin their ranked results before governance, deduplication and the existing four-citation cap. No policy ID is inserted; all evidence still comes from retrieval. Neither the topic-coverage abstention gate nor the cosine threshold changed. Local POL-006 cosines for keyboard, mouse, monitor and dock scope queries are respectively 0.588656, 0.574126, 0.602596 and 0.504248.

Regression coverage now includes direct keyboard, mouse, monitor and docking-station questions, planner scope queries, unrelated questions sharing equipment words, mixed-request deduplication/citation limits, and the INR 0 proposal. That proposal must allocate three keyboards from internal inventory, with zero unit prices and total, and include retrieved scope evidence. The live fixture additionally checks allocation source explicitly; the existing POL-006 assertion is unchanged. Reused live fixtures are labeled regressions/controls, not untouched held-out evidence.

Measured checks:

- Backend: 131/131 passed (17 upstream deprecation warnings).
- Original offline evaluator: 15/15 passed.
- Expanded offline evaluator: 25/25 passed; see `2026-12-10-equipment-offline-final.json`.
- Local encoder measurements: `2026-12-10-equipment-local-embeddings.json`.
- Initial Elasticsearch attempt: ConnectTimeout; preserved in `2026-12-10-equipment-before.json`. Both services were inactive, and noninteractive startup required sudo authentication. The user subsequently started the existing services.
- Real Elasticsearch regression set: 38/38 queries and 5/5 final planning cases passed. The service diagnostic also passed HTTPS/CA connectivity, seven indexed policy IDs, local encoder inference, BM25, vectors, fusion and planning (`2026-12-10-equipment-services.json`).
- Targeted live attempt: three logical calls, six HTTP attempts, all Gemini HTTP 503. Mixed equipment, onboarding and INR 0 cases were model-service failures; supplier and no-answer controls were not run because the existing circuit breaker stopped after three consecutive service failures. No semantic correctness was observed, no quota blocks were recorded, and no full suite was run. See `2026-12-10-equipment-live.json`; do not interpret its 0/5 aggregate as five behavior failures.
- PostgreSQL isolation succeeded: the disposable schema was cleaned up and `application_records_preserved` is true. Provider token usage is unavailable because no model response succeeded. The remaining check is a successful bounded live subset when Gemini is available; no provider/model or billing change is needed.

Follow-up using the existing Windows PostgreSQL connection: read-only connectivity passed against version 18.6; real Elasticsearch again passed 38/38 queries and 5/5 planning cases (`2026-12-10-equipment-relevance-retry.json`). The bounded live retry made five logical model calls and ten HTTP attempts: nine Gemini 503 responses and one successful response. Onboarding passed after retry; mixed equipment, INR 0, supplier policy and no-answer remained model-service failures, with zero observed semantic failures and zero quota blocks. The successful response reported 530 tokens. All five cases were attempted. The isolated schema was cleaned up and the preservation fingerprint covering existing application records and LangGraph checkpoint tables matched (`2026-12-10-equipment-live-retry.json`). The original attempt reports remain unchanged. No additional automatic retries are scheduled.

PostgreSQL is installed on Windows; Elasticsearch runs in WSL. A read-only connection through the unchanged existing `DATABASE_URL` succeeded against PostgreSQL 18.6 (`2026-12-10-windows-postgres-connectivity.json`). WSL PostgreSQL service status is not a connectivity check for that configured server. No PostgreSQL installation, server migration or persistent URL change is needed.

Reproduce from Ubuntu WSL with the existing Windows PostgreSQL service running. If Elasticsearch is stopped, start only that WSL service:

```bash
sudo systemctl start elasticsearch
cd /mnt/c/Projects/procureflow
/home/ashwin/venvs/procureflow/bin/python -m pytest -q
/home/ashwin/venvs/procureflow/bin/python -m scripts.evaluate_suite --output test-results/equipment-offline.json
/home/ashwin/venvs/procureflow/bin/python -m scripts.inspect_relevance --planning --output test-results/equipment-relevance.json
/home/ashwin/venvs/procureflow/bin/python -m scripts.check_retrieval --output test-results/equipment-services.json
```

Only after the real retrieval checks pass, run the bounded isolated live subset:

```bash
cd /mnt/c/Projects/procureflow && /home/ashwin/venvs/procureflow/bin/python -m scripts.evaluate_suite --live --allow-create-test-schema --ids live-zero live-mixed-equipment live-onboarding live-policy-supplier live-no-answer --pace-seconds 15 --max-attempts 2 --max-retry-wait-seconds 60 --max-model-calls 5 --output test-results/equipment-live.json
```

The existing runner requires disposable PostgreSQL schema isolation for both application tables and checkpoints, verifies preservation, and drops only its own schema. Existing reports, `.env`, database files and uncommitted work were preserved. No index writes, deployments, Docker changes, commits, pushes or frontend edits were performed. The conservative vocabulary gate can still abstain on unfamiliar valid language; these regressions do not establish general retrieval accuracy.
