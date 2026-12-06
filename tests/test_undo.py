import pytest
from app.store import db, get_request, save_request, catalogue
from test_workflow import create, decision, submit

def undo(client, headers, req):
    return client.post(f'/api/requests/{req["id"]}/undo-decision',headers=headers,json={'version':req['version']})

@pytest.mark.parametrize('choice',['approve','reject'])
def test_undo_and_review_again(client,requester,manager,choice):
    req=create(client,requester)
    decision(client,manager,req,choice)
    with db() as con: stock=catalogue(con)
    budget=client.get('/api/budget',headers=requester).json()
    result=undo(client,manager,req)
    assert result.status_code==200,result.text
    reopened=result.json()
    assert reopened['status']=='pending_approval' and reopened['version']==2
    assert reopened['data']['quote']==req['data']['quote']
    assert 'reviewed_by' not in reopened['data'] and 'approved_version' not in reopened['data']
    assert reopened['data']['trace'][-1]['step']=='Decision undone'
    assert 'undid' in reopened['data']['history'][-1]['text']
    assert any('undid' in a['event'] for a in client.get('/api/activity',headers=requester).json())
    assert undo(client,manager,req).status_code==409
    assert decision(client,manager,req).status_code==409
    assert submit(client,requester,req).status_code==409
    assert submit(client,requester,reopened).status_code==409
    with db() as con: assert catalogue(con)==stock
    assert client.get('/api/budget',headers=requester).json()==budget
    # Fresh checkpoint is created lazily, including following a restart.
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as restarted:
        assert decision(restarted,manager,reopened,'reject').json()['status']=='rejected'
        again=undo(restarted,manager,reopened).json()
        assert again['version']==3
        assert decision(restarted,manager,again).json()['status']=='approved'
        assert submit(restarted,requester,again).json()['status']=='submitted'
        assert undo(restarted,manager,again).status_code==409

def test_undo_permissions_and_invalid_states(client,requester,manager):
    req=create(client,requester)
    assert undo(client,manager,req).status_code==409
    decision(client,manager,req)
    assert undo(client,requester,req).status_code==403
    assert undo(client,{},req).status_code==401
    with db() as con:
        saved=get_request(con,req['id'])
        saved['data']['reviewed_by']='another-approver'
        save_request(con,saved)
    assert undo(client,manager,req).status_code==403
    with db() as con:
        saved=get_request(con,req['id'])
        saved['data']['reviewed_by']='manager'
        saved['owner']='manager'
        save_request(con,saved)
    assert undo(client,manager,req).status_code==403

def test_undo_requires_browser_csrf(client,requester,manager):
    req=create(client,requester)
    decision(client,manager,req)
    response=client.post('/api/session',headers={'Origin':'http://testserver'},json={'account_id':'manager'})
    assert response.status_code==200
    assert undo(client,{},req).status_code==403
    headers={'Origin':'http://testserver','X-CSRF-Token':response.json()['csrf']}
    assert undo(client,headers,req).status_code==200
