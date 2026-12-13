"""Explicitly isolated browser-test server; never connects to configured live data."""
import os
import tempfile
from pathlib import Path

def main():
    # Fail closed before importing app configuration or starting test services.
    root = Path(__file__).resolve().parents[1]
    if not (root / 'frontend/dist/index.html').is_file():
        raise RuntimeError('Build React first: cd frontend && npm run build')
    os.environ['PYTHON_DOTENV_DISABLED'] = '1'
    with tempfile.TemporaryDirectory(prefix='procureflow-browser-') as directory:
        os.environ.update(DATABASE_URL='sqlite:///' + str(Path(directory) / 'test.sqlite3'),
                          CHECKPOINT_PATH=str(Path(directory) / 'checkpoints.sqlite3'),
                          APP_MODE='demo', LLM_MODE='demo', RETRIEVAL_MODE='local',
                          ENTERPRISE_URL='', REQUESTER_TOKEN='demo-requester',
                          SECOND_REQUESTER_TOKEN='demo-colleague', APPROVER_TOKEN='demo-approver',
                          ENTERPRISE_TOKEN='demo-enterprise')
        from app.store import metadata, engine_for, database_url
        metadata.create_all(engine_for(database_url()))
        import uvicorn
        uvicorn.run('app.main:app', host='127.0.0.1', port=18000, access_log=False)

if __name__ == '__main__':
    main()
