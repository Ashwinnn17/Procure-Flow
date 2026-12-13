import asyncio
from concurrent.futures import ThreadPoolExecutor
import pytest
from fastapi.testclient import TestClient
from app.store import db, database_url, engine_for

PAYLOAD={'items':[{'category':'keyboard','quantity':3,'role':'general'}],'budget':0}
CHAT={'message':'Purchase 3 keyboards for general staff within INR 0'}


@pytest.mark.parametrize('path,payload',[('/api/requests',PAYLOAD),('/api/chat',CHAT)])
def test_replay_payload_conflict_and_new_operation(client,requester,path,payload):
    headers={**requester,'Idempotency-Key':'retry-operation'}
    first=client.post(path,headers=headers,json=payload)
    assert first.status_code==200,first.text
    assert client.post(path,headers=headers,json=payload).json()==first.json()
    changed={**payload,**({'budget':1} if path.endswith('requests') else {'message':'Purchase 4 keyboards within INR 0'})}
    assert client.post(path,headers=headers,json=changed).status_code==409
    other=client.post(path,headers={**requester,'Idempotency-Key':'new-operation'},json=payload)
    assert other.json()['request']['id']!=first.json()['request']['id']
    with db() as con:
        assert con.execute('SELECT count(*) AS n FROM requests').fetchone()['n']==2
        assert con.execute("SELECT count(*) AS n FROM audit WHERE event='proposal created'").fetchone()['n']==2


def test_user_and_operation_scope(client,requester):
    headers={**requester,'Idempotency-Key':'same-key'}
    a=client.post('/api/requests',headers=headers,json=PAYLOAD).json()['request']
    b=client.post('/api/requests',headers={'Authorization':'Bearer demo-colleague','Idempotency-Key':'same-key'},json=PAYLOAD).json()['request']
    c=client.post('/api/chat',headers=headers,json=CHAT).json()['request']
    assert len({a['id'],b['id'],c['id']})==3
    assert a['owner']!=b['owner']


@pytest.mark.parametrize('path,payload',[('/api/requests',PAYLOAD),('/api/chat',CHAT)])
def test_concurrent_planning_commits_once(client,requester,monkeypatch,path,payload):
    from app.workflow import planning_graph
    original=planning_graph.ainvoke
    arrived=0
    barrier=None
    async def concurrent(*args,**kwargs):
        nonlocal arrived,barrier
        if barrier is None: barrier=asyncio.Event()
        arrived+=1
        if arrived==2: barrier.set()
        await asyncio.wait_for(barrier.wait(),5)
        return await original(*args,**kwargs)
    monkeypatch.setattr(planning_graph,'ainvoke',concurrent)
    headers={**requester,'Idempotency-Key':'race'}
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures=[pool.submit(client.post,path,headers=headers,json=payload) for _ in range(2)]
        responses=[f.result(timeout=15) for f in futures]
    assert all(r.status_code==200 for r in responses)
    assert responses[0].json()==responses[1].json()
    with db() as con:
        assert con.execute('SELECT count(*) AS n FROM requests').fetchone()['n']==1
        assert con.execute("SELECT count(*) AS n FROM audit WHERE event='proposal created'").fetchone()['n']==1


def test_failed_planning_can_retry_but_cannot_change_payload(client,requester,monkeypatch):
    from app.workflow import planning_graph
    from fastapi import HTTPException
    original=planning_graph.ainvoke
    async def unavailable(*args,**kwargs): raise HTTPException(503,'Temporary test failure')
    monkeypatch.setattr(planning_graph,'ainvoke',unavailable)
    headers={**requester,'Idempotency-Key':'failed-plan'}
    assert client.post('/api/requests',headers=headers,json=PAYLOAD).status_code==503
    assert client.post('/api/requests',headers=headers,json={**PAYLOAD,'budget':1}).status_code==409
    monkeypatch.setattr(planning_graph,'ainvoke',original)
    assert client.post('/api/requests',headers=headers,json=PAYLOAD).status_code==200


def test_commit_then_checkpoint_failure_replays_and_review_recovers(client,requester,manager,monkeypatch):
    from app.main import app
    original=app.state.approval_graph.ainvoke
    from fastapi import HTTPException
    async def interrupted(*args,**kwargs): raise HTTPException(503,'Simulated crash after commit')
    monkeypatch.setattr(app.state.approval_graph,'ainvoke',interrupted)
    headers={**requester,'Idempotency-Key':'committed'}
    assert client.post('/api/requests',headers=headers,json=PAYLOAD).status_code==503
    monkeypatch.setattr(app.state.approval_graph,'ainvoke',original)
    replay=client.post('/api/requests',headers=headers,json=PAYLOAD)
    assert replay.status_code==200
    req=replay.json()['request']
    assert client.post(f"/api/requests/{req['id']}/decision",headers=manager,json={'version':1,'decision':'approve'}).status_code==200
    assert client.post('/api/requests',headers=headers,json=PAYLOAD).json()==replay.json()
    with db() as con: assert con.execute('SELECT count(*) AS n FROM requests').fetchone()['n']==1


def test_atomic_rollback_and_restart(client,requester,monkeypatch):
    from app import idempotency
    from app.main import app
    from fastapi import HTTPException
    original=idempotency.complete
    def crash(*args): raise HTTPException(503,'Simulated transaction failure')
    headers={**requester,'Idempotency-Key':'rollback'}
    monkeypatch.setattr(idempotency,'complete',crash)
    assert client.post('/api/requests',headers=headers,json=PAYLOAD).status_code==503
    with db() as con:
        assert con.execute('SELECT count(*) AS n FROM requests').fetchone()['n']==0
        assert con.execute('SELECT count(*) AS n FROM audit').fetchone()['n']==0
    monkeypatch.setattr(idempotency,'complete',original)
    created=client.post('/api/requests',headers=headers,json=PAYLOAD).json()
    engine_for(database_url()).dispose()
    # New application lifespan/checkpointer, same persisted test database.
    with TestClient(app) as restarted:
        assert restarted.post('/api/requests',headers=headers,json=PAYLOAD).json()==created


def test_key_validation(client,requester):
    for value in [' ', 'x'*129]:
        assert client.post('/api/requests',headers={**requester,'Idempotency-Key':value},json=PAYLOAD).status_code==422


def test_failed_interpretation_retries_without_poisoning_creation(client,requester,monkeypatch):
    from app import main
    original=main.interpret
    async def unavailable(*args): raise RuntimeError('Simulated model outage')
    monkeypatch.setattr(main,'interpret',unavailable)
    headers={**requester,'Idempotency-Key':'model-recovery'}
    assert client.post('/api/chat',headers=headers,json=CHAT).status_code==503
    with db() as con: assert con.execute('SELECT count(*) AS n FROM requests').fetchone()['n']==0
    monkeypatch.setattr(main,'interpret',original)
    first=client.post('/api/chat',headers=headers,json=CHAT)
    assert first.status_code==200
    assert client.post('/api/chat',headers=headers,json=CHAT).json()==first.json()
