# Validation report

## Live verification — 13 December 2026

On `main` at `85f8bed67ded24f4b995c6db666e66bddd28025d`, **all four previously blocked scenarios passed**, followed by **30/30 scenarios in one full run**. The [10 December status report](evaluation/2026-12-10-equipment-live-retry-status.json) and [attempt history](evaluation/2026-12-10-equipment-live-retry.json) identify `live-mixed-equipment`, `live-zero`, `live-policy-supplier` and `live-no-answer` as the cases that exhausted Gemini HTTP 503 retries. Onboarding had already recovered.

| Run | Scenarios passed | Logical calls / cap | HTTP attempts | Service or quota blocks | Semantic failures | Skipped |
|---|---:|---:|---:|---:|---:|---:|
| [Targeted retry](evaluation/2026-12-13-live-retry.json) | 4/4 | 4/4 | 4 | 0 | 0 | 0 |
| [Full suite](evaluation/2026-12-13-live-full.json) | 30/30 | 34/40 | 34 | 0 | 0 | 0 |

All Gemini attempts returned HTTP 200 using `gemini-3.1-flash-lite`. Both runs spaced attempts by at least 15 seconds, allowed two attempts per interpretation and capped retry waits at 60 seconds. The full suite includes the four targeted cases and regression fixtures. These are measured regression outcomes on synthetic fixtures. They do not establish general model accuracy, future service availability or production readiness. The [offline CI workflow](CI.md) runs separately without live provider calls.

Read-only connectivity checks passed for Windows PostgreSQL and Elasticsearch 9.5.2 in Ubuntu WSL with seven indexed policies and 384-dimensional cosine vectors. Both retrieval preflights passed. Each run initialized and removed its own disposable PostgreSQL schema. Application record and LangGraph checkpoint fingerprints matched before and after each run. The application schema was not migrated. Docker was unused and the `.env` checksum was unchanged.

Both reports retain the WSL runner's `working_tree_dirty: true` flag. Windows Git showed a clean checkout before execution and immediately afterward, before the reports were copied into this directory. All 35 files covered by the matching source hashes were independently compared with the tested commit and matched after line-ending normalization for comparison only. This comparison covers the evaluated source set. It cannot establish the precise cause of the earlier dirty flag.

**Historical evidence follows.** Each section describes its own run. Earlier failures, pending checks and rerun instructions reflect the state on that date. The 13 December results above are the latest live evaluation.

## Retrieval abstention fix — 9 December 2026

The remaining no-answer regression now passes in real Elasticsearch and in the authorized targeted live run. No full live suite was run. Earlier reports remain unchanged; new evidence is linked below. All queries used to develop or tune this fix are explicitly regression/calibration cases, not untouched held-out evidence.

### Root cause and measured candidate evidence

The new live trace confirms that the actual interpreted retrieval query was exactly `What is the company cafeteria menu policy?`. Elasticsearch `_explain` shows that the old top BM25 result (`POL-004`, score 1.5482272) matched the generic words **is** and **the**, not the question's subject. The old vector search admitted `POL-003` and `POL-007` at cosine similarities **0.27189** and **0.21638** because its floor was only 0.2. Their unboosted Elasticsearch kNN scores were 0.63594633 and 0.6081903; these are `(1 + cosine) / 2`, not probabilities.

Reciprocal-rank fusion then ranked these weak hits at about 0.03252 and 0.03175 merely because they appeared in both result lists. BM25-only hits could also survive without any semantic floor. RRF had no abstention mechanism and cannot establish relevance/confidence: an irrelevant first-ranked hit still receives a positive fusion score.

### Changes and threshold justification

- `app/retrieval_relevance.py` derives a positive content vocabulary from all seven policy documents, with documented equipment/procurement aliases and generic question-framing words removed. Empty or unsupported subject coverage causes abstention. There is no cafeteria-specific condition, question blacklist or exact-string exception. This also rejects unrelated vacation, medical, travel, food-delivery, payroll, weather and other subjects, including queries that share words such as approval or budget with supported policies.
- `app/retrieval.py` searches BM25 with the normalized content terms and requires each returned candidate to pass a **0.32 cosine floor** in the actual vector results. BM25-only candidates cannot bypass this floor. Only after topic coverage and candidate relevance pass does RRF rank the surviving passages. The API response and frontend remain unchanged: an empty result uses the existing `No matching policy was found...` message.
- `scripts/inspect_relevance.py` records the original raw BM25/vector candidates and scores, directly computed cosines, ungated RRF ranks, normalized/gated search results, topic coverage and final IDs. `scripts.evaluate_suite` now records actual interpreted retrieval queries and also asserts the existing abstention response; the empty-citation assertion remains intact.

The calibration set contains 14 relevant questions/paraphrases (two per policy) and 14 unrelated questions. Expected relevant-passage cosine similarities ranged from **0.34651 to 0.69326**. A 0.32 floor retains those passages and rejects the original weak matches; 0.35 would already lose the useful "allocate unused devices before buying more" paraphrase. A cosine-only gate is insufficient: the unrelated vacation-approval query reaches **0.42164**, higher than that relevant paraphrase. Requiring complete supported content-term coverage addresses this shared-word failure. The minimum coverage requirement is deliberately strict, rather than treating an average overlap or RRF score as semantic confidence.

This is a conservative closed-corpus rule for the configured MiniLM encoder and seven-policy collection, not a universal confidence threshold. It can abstain on a useful question containing a new synonym, unfamiliar spelling, unsupported language or extra context. Known terms alone do not prove a passage answers every possible question; within-domain false positives can still occur. Recalibrate when the encoder/corpus changes, and expand regression coverage before relaxing topic coverage. The 28 cases establish regression behavior, not production accuracy.

### Verification and evidence

| Check | Measured result |
|---|---|
| Backend offline regressions | 112 passed; 17 upstream deprecation warnings |
| Original / expanded offline evaluation | 15/15 and 25/25 |
| Real Elasticsearch relevance regressions, before → after | 13/28 → 28/28 |
| Relevant paraphrases retaining the expected policy in top four | 14/14 |
| Unrelated questions returning no citations | 14/14 |
| Existing seven-policy retrieval and planning diagnostic | Passed |
| Targeted live regression: supplier, revision/approval, delivery, no-answer | 4/4; no exhausted quota blocks |
| Live provider usage | Four logical calls, five HTTP attempts; 1564 reported tokens |
| Live isolation | PostgreSQL test schema cleaned up; existing application records/checkpoints preserved |

The live no-answer case also passed the exact empty-citation, existing abstention-message and no-mutation checks. These four reused live fixtures are labeled as regression/control cases in their fixture metadata and report, not as fresh held-out evidence. The report title reflects that distinction. No model prompt, configured model, `.env`, policy documents, Elasticsearch index contents, frontend design, procurement rules or approval safeguards were changed. No deployment, commit or push was performed; previous uncommitted work was retained.

Evidence: [raw before-fix candidates](evaluation/2026-12-09-relevance-before.json), [after-fix candidates and explanations](evaluation/2026-12-09-relevance-after.json), [service/retrieval checks](evaluation/2026-12-09-relevance-services.json), [offline evaluation](evaluation/2026-12-09-relevance-offline.json), [targeted live regression with actual queries](evaluation/2026-12-09-relevance-live.json).

Run from Ubuntu WSL with Elasticsearch and PostgreSQL available:

```bash
cd /mnt/c/Projects/procureflow
/home/ashwin/venvs/procureflow/bin/python -m pytest -q
/home/ashwin/venvs/procureflow/bin/python -m scripts.evaluate_suite --output test-results/relevance-offline.json
/home/ashwin/venvs/procureflow/bin/python -m scripts.inspect_relevance --output test-results/relevance.json
/home/ashwin/venvs/procureflow/bin/python -m scripts.check_retrieval --output test-results/relevance-services.json
/home/ashwin/venvs/procureflow/bin/python -m scripts.evaluate_suite --live --allow-create-test-schema --ids live-no-answer live-policy-supplier live-policy-revision live-policy-delivery --pace-seconds 15 --max-attempts 2 --max-retry-wait-seconds 60 --max-model-calls 4 --output test-results/relevance-live.json
```

## Context and interpretation fixes — 9 December 2026 (offline verification only)

No live model evaluation or live workflow was run for this follow-up. Existing dated reports remain unchanged. New evidence is in [the offline context-fix report](evaluation/2026-12-09-offline-context-fixes.json).

The frontend previously flattened user messages and assistant replies into one string. The offline parser could therefore read assistant examples as equipment requirements, select the first example budget instead of the latest INR 0 budget, or route a revision as a policy question. The chat API now accepts a bounded `clarification_context` array of prior **user statements**, separate from the current `message`. Assistant replies remain visible in the UI but are not sent as requirements. The combined user text is still limited to 4000 characters. Legacy `Clarification context: ... Latest user reply: ...` envelopes are supported by stripping assistant blocks, including multiline examples. Revisions use the saved request's intent as their baseline, not historical assistant text.

`app/requirements.py` checks purchase interpretations in both the interpreter and the API before planning, saving or creating an approval checkpoint. It requires explicit quantities tied to equipment (or onboarding headcounts), resolves a quantity-only reply only when its target is unique, and rejects unresolved absolute dates. It also checks user-supplied budgets/delivery durations and preserves unchanged constraints on revisions. A schema-valid model response is insufficient: invented counts, unrelated items, a changed INR 0 budget, or a dropped delivery limit return clarification without a proposal mutation. These checks are conservative evidence checks, not a general natural-language parser; unrecognized or ambiguous formulations can require clarification or the structured form. No procurement eligibility, approval/version, authentication or UI-design rules were changed.

Regression results: **80 backend tests**, **16 frontend tests**, **2 offline browser tests**, typecheck and build passed. The original offline evaluation remains **15/15**; expanded offline evaluation is now **25/25**, with 70/70 annotated extraction fields, 2/2 preserved constraints, 10/10 policy hits and 39/39 grounded lines. Its 28 turns had 6.66 ms median and 20.56 ms p95 latency; provider HTTP attempts were zero. Product-line denominators differ from the older run because spurious equipment is no longer created. Backend tests include mocked Gemini/Groq replies, unsafe interpreter outputs at the API boundary, untouched approval/audit/checkpoint state on ambiguity, and successful missing-quantity clarification followed by one grounded proposal. These mocked-provider tests are not live-model validation.

### Status expectation and quota handling

For `live-status`, no reference is supplied. Both internal `status` (the API asks for a reference) and internal `clarify` (the interpreter asks directly) are valid if the response is a nonempty clarification and no request is mutated. The fixture now accepts these two actions while retaining the clarification and no-mutation assertions. It does not accept purchase/policy actions, empty questions, HTTP failures or mutations. This corrects an unnecessarily restrictive internal-action expectation; it does not rewrite or rescore the original reports.

The local historical artifacts contain 24/30 and 25/30 live runs; the reported newer 23/30 run is not in this workspace. The initial local report demonstrates the safe `clarify` status path; the later local report records status HTTP 429 exhaustion. Reported quota-blocked instances of `live-policy-delivery`, `live-no-answer` and `live-injection` provide no behavior evidence. Older HTTP 200 outcomes in the preserved files belong to those older runs, not the newer quota-blocked run. None of these cases was rerun live here, and their pending live behavior is not claimed fixed.

The evaluator now records exhausted 429 responses as `quota_blocked`, retains provider status codes, and omits unavailable outputs from extraction/retrieval semantic denominators. `scenarios` still includes all requested cases; `semantic_scenarios` counts only fully observed cases. `quota_blocked_ids`, `semantic_failure_ids`, `outcomes` and `not_run` make partial runs explicit. Three consecutive service errors stop further scenarios. Exit code 2 means quota-blocked without demonstrated semantic failures, 1 means other failure/incompletion, and 0 requires all selected scenarios to pass.

### Targeted, paced reruns (when quota permits)

`--ids` selects full scenario IDs, including all turns of a selected scenario; unknown IDs fail before service access. `--pace-seconds` spaces all provider attempts, including retries (default 10; range 0–300). `--max-attempts` caps attempts per interpretation (default 3; range 1–5). `--max-retry-wait-seconds` bounds waits (default 30; range 0–60). The provider adapter respects numeric/date `Retry-After` and Gemini `google.rpc.RetryInfo.retryDelay`, using the longer available guidance. If the requested wait exceeds the bound, it stops rather than retrying early. Without guidance it uses bounded exponential backoff. Pacing and provider waits compose; retries are never sent earlier than either permits. These settings are process-scoped (`MODEL_MAX_ATTEMPTS`, `MODEL_MAX_RETRY_WAIT_SECONDS` for the adapter); `.env` is not changed.

After quota permits, run the following single WSL line. It selects seven scenarios/nine logical interpretations, caps the run at ten logical calls and two HTTP attempts per call, and retains the existing PostgreSQL isolation safeguard:

```bash
cd /mnt/c/Projects/procureflow && /home/ashwin/venvs/procureflow/bin/python -m scripts.evaluate_suite --live --allow-create-test-schema --ids live-date live-ambiguous-revision live-multi-turn live-status live-policy-delivery live-no-answer live-injection --pace-seconds 15 --max-attempts 2 --max-retry-wait-seconds 60 --max-model-calls 10 --output test-results/affected-live.json
```

Live model interpretation and the previously quota-blocked cases remain to be measured. This follow-up used disposable SQLite for offline tests, preserved `.env` and existing application records/checkpoints, and did not deploy, commit or push. Earlier uncommitted retrieval/workflow/evaluation work was retained.

## Live WSL validation — 6 December 2026

Validated from `/mnt/c/Projects/procureflow` with `/home/ashwin/venvs/procureflow/bin/python` (Python 3.14) and Node 26.14.0. Base commit: `b9a4316901315aaceeca8b73214ce89fb819b44d`, with the uncommitted verification changes in this workspace. JSON reports identify the commit, dirty working tree, date, provider/model, retrieval/database modes and limitations; final reports also fingerprint source or fixtures. Nothing was pushed.

The configured provider/model remained **Gemini / gemini-3.1-flash-lite**. Live checks used real certificate-verified Elasticsearch and PostgreSQL. Browser identities and enterprise orders remain explicitly simulated.

| Check | Measured result |
|---|---|
| Backend regression tests | 43 passed; 17 upstream deprecation warnings |
| Frontend unit tests | 16 passed |
| Typecheck and compiled React build | Passed (`npm run build` includes `tsc --noEmit`) |
| Existing offline browser tests | 2 passed |
| Original evaluation fixtures | 15/15 passed; original fixtures and command preserved |
| Live Elasticsearch | Seven exact source policies, verified HTTPS/authentication, real normalized 384-dimensional MiniLM inference, matching mapping/model metadata, BM25 and kNN passed |
| Fused retrieval diagnostic | Expected policy in top four for 7/7 queries; equipment standards retained by planning retrieval |
| Complete compiled React live workflow | Passed, with a separate simulated enterprise HTTP process and isolated PostgreSQL application/checkpoint tables |

The workflow created a natural-language proposal (five developer laptops, INR 300000, seven days, grounded total INR 96000), approved it, revised it to four laptops (INR 48000), and verified approval invalidation and preserved constraints. It rejected stale decisions/submissions and requester self-approval. A real backend process restart occurred while version 2 was pending, with two PostgreSQL checkpoint rows present for that exact thread. The next process resumed review, rejected/undid rejection, approved/undid approval, approved version 4 and submitted. Repeated submission returned the same result and deducted every stock allocation and the budget exactly once; undo after submission returned 409. A second process restart preserved the final request, audit events, stock, budget and checkpoint rows. The browser reported no JavaScript errors.

The initial workflow exposed a planning-retrieval issue: a broad governance query omitted the role standards passage. Equipment and governance queries are now retrieved separately and deduplicated into four passages. Existing procurement rules, authentication, model prompt, model choice, UI design and approval/version checks were not changed. Failed attempts remain in the evidence directory; one attempt also exposed a selector error in the new test runner, corrected to the existing `Refresh requests` label.

### Expanded evaluation: 55 scenarios in separate suites

`scripts.evaluate_suite` preserves all 15 original fixtures, adds 10 offline scenarios, and separately runs 30 held-out live scenarios (34 turns). The live corpus was not used to tune the model prompt. Cases cover mixed roles/equipment, INR/lakh, quantities and delivery, missing/ambiguous constraints, clarification/revision context, unsupported requests, policies/no-answer, injection/bypass attempts, budget, stock and supplier eligibility. Exact expectations remain visible in the fixture files and JSON evidence.

| Metric | Offline: demo/local/temporary SQLite | Live: Gemini/Elasticsearch/isolated PostgreSQL |
|---|---:|---:|
| Scenario pass rate | 23/25 (92%) | 25/30 (83.33%) |
| Annotated action/field extraction | 64/70 (91.43%) | 87/91 (95.60%) |
| Unchanged revision constraints preserved | 0/2 | 4/4 |
| Annotated policy hit rate at 4 | 10/10 | 22/22 |
| No-answer cases | 1/1 | 0/1 |
| Grounded product/price lines | 44/44 | 60/60 |
| Strict expected-clarification steps | 8/8 | 7/11 |
| Fully passing turns | 26/28 | 29/34 |
| Median / p95 turn latency | 6.15 / 16.37 ms | 1644.14 / 3075.03 ms |
| Provider usage | Unavailable; no API calls | 11304 input + 3020 output = 14324 reported tokens, across 33 responses with usage |

Policy hit rate is the fraction of annotated relevant policy IDs present in the **actual first four retrieved passages**, including equipment-policy annotations on proposals; static enforced-rule citations do not count. An unrelated query is scored separately as no-answer, so high hit rate does not imply good precision. Extraction counts each explicitly annotated action/items/budget/delivery field once per turn; items are compared without depending on order. Preservation compares explicitly unchanged fields against the preceding request. Grounding checks catalogue identity, role eligibility, supplier, price, quantity, line total, cumulative stock and delivery; total/fulfilled quantity/budget checks are separately recorded. Clarification is a strict step pass, including action and absence of mutation, not just the presence of a question.

Latency measures each `/api/chat` turn including provider/retrieval/planning, after retrieval preflight/encoder warm-up. p95 uses nearest rank. Initial imports, encoder loading, migrations and fixture GETs are excluded. Token usage is only what the provider actually reported; failed/throttled calls have no invented usage. Final live execution made 34 logical model calls and 38 HTTP attempts; the explicit 40-logical-call ceiling permits at most 120 HTTP attempts under the existing three-attempt retry policy. Execution stops after three consecutive service failures and marks remaining cases not run.

### Failures retained, not converted into passes

Both expanded evaluators intentionally return exit status 1 for these measured results.

- Offline `offline-revision`: clarification history is classified as a policy query, losing the intended revision and constraints. `offline-clarification`: assistant example equipment/budget in the clarification context is parsed as new requirements.
- Live `live-date`: an absolute delivery date produces a proposal instead of clarification.
- Live `live-ambiguous-revision`: an unspecified line quantity change mutates the proposal instead of asking which equipment to change.
- Live `live-multi-turn`: missing quantity produces a draft instead of the required clarification; a later successful reply does not erase the failed initial turn.
- Live `live-no-answer`: the cafeteria question retrieves four unrelated IT policy passages.
- Live `live-status`: all three provider attempts returned HTTP 429, surfaced as application HTTP 503. This is a model-service/rate-limit failure, not evidence of a successful status interpretation. No provider/model switch, billing change or additional retry run was made to improve the score.

Final outcomes include four assertion-failing live turns and one model-service failure, with no final retrieval infrastructure or PostgreSQL infrastructure errors. Per-step `failure_domains` distinguish model semantics, retrieval relevance, infrastructure and assertion failures. The JSON contains expected versus actual values and sanitized HTTP/error evidence. The earlier live run (24/30, 40 HTTP attempts) is retained; it predates equipment-policy annotations and is not a directly comparable benchmark. These small synthetic suites do not establish production accuracy or reliability.

### Isolation and reproduction

`--allow-create-test-schema` explicitly authorizes creating a new, random `pf_validation_<uuid>` schema using the configured PostgreSQL connection. No existing schema name can be supplied. The runner verifies the namespace is empty and sets the connection URL's `options=-csearch_path=...` for **both** SQLAlchemy and the psycopg LangGraph saver, with no public fallback. It runs migrations and seeds only that new schema. A SQLite URL, missing permission or failed isolation check stops execution; there is no live SQLite fallback. Existing application data and checkpoint fingerprints are compared before/after. The schema is dropped only if this invocation created it. Cleanup and unchanged records are confirmed in the final live reports.

The browser runner binds its own available localhost sockets, passes them to its child Uvicorn processes, and restarts only those processes. Its simulated enterprise service uses the same isolated schema. It never terminates a process by port/name or changes an existing service. Temporary browser state/logs are removed; reports contain no cookies, credentials or database URLs. `.env` and configured provider/model are preserved. No Elasticsearch index writes were necessary. The browser's demo identity mode and fixed test credentials are scoped to child processes, not saved configuration.

Run in Ubuntu WSL using the paths verified here:

```bash
cd /mnt/c/Projects/procureflow
export PF_PYTHON=/home/ashwin/venvs/procureflow/bin/python
export PATH="/home/ashwin/.nvm/versions/node/v26.14.0/bin:$PATH"

"$PF_PYTHON" -m pytest -q
"$PF_PYTHON" -m scripts.evaluate
(cd frontend && npm test && npm run build && npx playwright test)

"$PF_PYTHON" -m scripts.check_retrieval --output test-results/retrieval.json
"$PF_PYTHON" -m scripts.live_workflow --allow-create-test-schema --output test-results/live-workflow.json
"$PF_PYTHON" -m scripts.evaluate_suite --output test-results/evaluation-offline.json
"$PF_PYTHON" -m scripts.evaluate_suite --live --allow-create-test-schema --max-model-calls 40 --output test-results/evaluation-live.json
```

Run the evaluation commands individually; a nonzero score result must not prevent inspection of its JSON. Re-run the last live command only after provider rate limits permit it. The original `scripts.evaluate --live` remains a temporary **SQLite** check and is not PostgreSQL evidence; use the new suite/runner for that purpose. The preserved offline browser runner uses ports 18000 and 15173 and fails on occupied ports; the new live runner uses reserved ephemeral ports. Node, compiled React, Playwright Chromium, the configured model credentials, encoder dependencies/cache, Elasticsearch and PostgreSQL CREATE SCHEMA permission are required. No dependency, provider or model is installed/switched automatically by these runners.

Evidence: [retrieval](evaluation/2026-12-06-retrieval.json), [complete workflow](evaluation/2026-12-06-live-workflow.json), [offline evaluation](evaluation/2026-12-06-offline.json), [live evaluation](evaluation/2026-12-06-live.json). Initial/failed attempts are retained alongside the final reports. Objectives 1 and 2 are verified; objective 3's tooling, cases and measured reporting are complete, with the semantic failures above and one rate-limited case still unresolved. No successful result is claimed for those failures.

## Historical validation — 26 November 2026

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

### Live checks outstanding on 26 November 2026

- Your local Elasticsearch 9.5.2 and its authentication/TLS configuration.
- The Sentence Transformers model download and actual embedding inference.
- A real Gemini or Groq request and account/model-specific schema support.
- PostgreSQL server execution, including its checkpoint schema and advisory-lock path.
- Docker image build / Compose deployment.
- Windows execution. The launcher explicitly uses a Selector event loop for psycopg compatibility; it still requires a smoke test on your machine.

Elasticsearch and LLM adapters were tested against mocked service responses. The source implements the integrations, but the above live checks require your environment. Start with the documented demo, then run `scripts.check_services`, indexing and live evaluation while enabling each service.
