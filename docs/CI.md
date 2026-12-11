# Offline continuous integration

[`.github/workflows/tests.yml`](../.github/workflows/tests.yml) runs on every push and pull request. It uses an Ubuntu GitHub-hosted runner, Python 3.12 and Node 24, with a 25-minute job limit and a five-minute browser-step limit. A newer run on the same ref cancels the older run. Repository permission is limited to `contents: read`; checkout credentials are not persisted.

The workflow installs `requirements-dev.txt` (including the pinned application dependencies), installs frontend dependencies with `npm ci`, and installs the lockfile-selected Playwright Chromium and Linux browser dependencies. It does not install the optional embedding stack. Required checks run in this order:

1. Backend tests, with a JUnit report.
2. Original offline evaluation (`scripts.evaluate`).
3. Expanded offline evaluation (`scripts.evaluate_suite`, without `--live`).
4. Frontend unit/component tests.
5. TypeScript checking.
6. React production build.
7. Offline Playwright tests of the compiled React app and the development proxy.

All required commands propagate their exit status. There is no `continue-on-error`, score suppression, retry that masks a failed test, or live-model fallback. Playwright also rejects focused `test.only` tests in CI. Earlier failed steps may prevent dependent checks from running; the job still fails.

## Isolation and cleanup

CI disables dotenv loading with `PYTHON_DOTENV_DISABLED=1`, explicitly selects `APP_MODE=demo`, `LLM_MODE=demo`, `RETRIEVAL_MODE=local`, empties external enterprise/provider settings, and sets fallback database/checkpoint locations under the runner's temporary directory. Each backend fixture, evaluation and browser server creates its own temporary SQLite data. Test-only bearer tokens identify synthetic demo users; no GitHub provider/database secrets are needed or referenced. There is no Docker, PostgreSQL service, Elasticsearch service, Windows database connection, model inference/download or provider call. Provider/retrieval contract tests use mocks.

`scripts.frontend_test_server` checks for `frontend/dist/index.html` before starting, disables dotenv loading itself and forces isolated offline configuration before importing the application. The production build must exist even when browser tests are launched locally.

Playwright uses `PF_PYTHON` as a single executable path, defaulting to `python` from `PATH`. Its working directory is derived from the config file rather than a personal workspace path. Ports 18000 and 15173 are reserved for this test backend and Vite; occupied ports cause failure rather than reusing or terminating another service. Playwright owns both child servers and requests graceful SIGTERM shutdown, with a five-second grace period. The backend then closes its temporary database/checkpoint context. Abrupt job cancellation is additionally bounded by the disposable hosted runner. Your normal backend on port 8000 is not involved.

## Failure evidence

On failure, the workflow uploads only the offline JUnit XML, the two synthetic evaluation JSON files, browser failure screenshots and browser error-context Markdown, retained for seven days. It does not upload `.env`, databases, backup files, the whole `test-results` directory, or network traces. Missing optional artifacts do not hide the failed check. Screenshots and reports are produced from synthetic isolated fixtures, not application records.

## Local reproduction

Activate a Python environment with `requirements-dev.txt` installed and use a compatible Node installation. The commands below are for a POSIX shell; set equivalent process environment variables when using PowerShell. They leave `.env` unchanged.

```bash
export PYTHON_DOTENV_DISABLED=1 APP_MODE=demo LLM_MODE=demo RETRIEVAL_MODE=local
export DATABASE_URL=sqlite:///:memory: CHECKPOINT_PATH=:memory:
export ENTERPRISE_URL= GEMINI_API_KEY= GROQ_API_KEY= ELASTICSEARCH_URL= ELASTICSEARCH_API_KEY=
export REQUESTER_TOKEN=demo-requester SECOND_REQUESTER_TOKEN=demo-colleague
export APPROVER_TOKEN=demo-approver ENTERPRISE_TOKEN=demo-enterprise
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
export PF_PYTHON="$(command -v python)"
python -m pytest -q --junitxml=test-results/ci/backend.xml
python -m scripts.evaluate --output test-results/ci/original-offline.json
python -m scripts.evaluate_suite --output test-results/ci/expanded-offline.json
cd frontend
npm ci
npx playwright install --with-deps chromium
npm test
npm run check
npm run build
npx playwright test
```

Dependency/browser installation uses public package registries; running the checks uses only offline fixtures and local browser servers. System browser dependencies may require administrator privileges locally. `PF_PYTHON` can point to a virtual environment executable, including a path containing spaces; it is not a shell command or argument list.

Local validation is not a GitHub Actions run. The complete source, tests, evaluation fixtures and workflow were subsequently published to `work/procureflow-verification-idempotency-ci` at the user's explicit request, without merging into main. Fresh hosted dependency installation and all checks are now verified as described below; failure-artifact delivery remains untested.

Local validation on 11 December 2026 used the installed WSL Python 3.14.4 and Node 26.14.0 with dotenv disabled and the CI offline settings: 141 backend tests, 15/15 original evaluation cases, 25/25 expanded cases, 19 frontend tests and 2/2 browser tests passed. TypeScript checking and the production build passed. The browser backend shut down cleanly. Workflow YAML/check ordering and the missing-build guard were checked; installed direct dependency metadata permits Python 3.12. These results do not establish a fresh Python 3.12/Node 24 install or an actual hosted CI run. Local reports are under `test-results/ci-local/`, with the command log at `test-results/ci-local-run.log`.

## Hosted verification

[GitHub Actions run 48847436530](https://github.com/Ashwinnn17/Procure-Flow/actions/runs/48847436530) passed at commit `a926e0ae89cf5caa89ffa97473bc7937f2e0a58e` using CPython 3.12.16 and Node 24.22.3. Backend dependency installation, `npm ci`, Chromium/system dependency installation, 141 backend tests, 15/15 original and 25/25 expanded offline cases, 19 frontend tests, TypeScript, the React build and 2/2 Playwright tests all passed. The browser backend logged a clean shutdown. No live services or provider secrets were used.

The initial hosted attempt was rejected before job startup because `runner.temp` is unavailable in job-level `env`. Temporary SQLite paths are now initialized at step scope through `$RUNNER_TEMP` and `$GITHUB_ENV`, with an in-memory fallback. No tests were removed or suppressed. The successful run skipped the failure-artifact step and produced zero artifacts, so artifact upload remains **untested**, rather than claimed successful. A later documentation-only commit is independently checked by the branch's subsequent run.
