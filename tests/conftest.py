import pytest
from fastapi.testclient import TestClient
from app.store import metadata, engine_for

@pytest.fixture
def client(tmp_path,monkeypatch):
    url='sqlite:///'+str(tmp_path/'test.sqlite3')
    monkeypatch.setenv('DATABASE_URL',url)
    monkeypatch.setenv('CHECKPOINT_PATH',str(tmp_path/'checkpoints.sqlite3'))
    monkeypatch.setenv('APP_MODE','demo')
    monkeypatch.setenv('LLM_MODE','demo')
    monkeypatch.setenv('RETRIEVAL_MODE','local')
    monkeypatch.delenv('ENTERPRISE_URL',raising=False)
    for name in ['REQUESTER_TOKEN','SECOND_REQUESTER_TOKEN','APPROVER_TOKEN','ENTERPRISE_TOKEN']:
        monkeypatch.delenv(name,raising=False)
    metadata.create_all(engine_for(url))
    from app.main import app
    with TestClient(app) as c: yield c

@pytest.fixture
def requester(): return {'Authorization':'Bearer demo-requester'}
@pytest.fixture
def manager(): return {'Authorization':'Bearer demo-approver'}

@pytest.fixture(autouse=True)
def isolated_network_config(monkeypatch):
    for key in ['HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','http_proxy','https_proxy','all_proxy']:
        monkeypatch.delenv(key,raising=False)
