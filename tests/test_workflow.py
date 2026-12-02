from app.store import db, catalogue

def create(client,headers,message='5 developer laptops within ₹3 lakh'):
    response=client.post('/api/chat',headers=headers,json={'message':message})
    assert response.status_code==200,response.text
    return response.json()['request']

def decision(client,manager,req,choice='approve'):
    return client.post(f"/api/requests/{req['id']}/decision",headers=manager,json={'version':req['version'],'decision':choice})

def submit(client,headers,req):
    return client.post(f"/api/requests/{req['id']}/submit",headers=headers,json={'version':req['version']})

def test_end_to_end_and_idempotency(client,requester,manager):
    req=create(client,requester)
    assert req['data']['quote']['total']==96000
    assert sum(l['quantity'] for l in req['data']['quote']['lines'] if l['source']=='internal')==3
    assert submit(client,requester,req).status_code==409
    assert decision(client,requester,req).status_code==403
    assert decision(client,manager,req).json()['status']=='approved'
    assert submit(client,requester,req).json()['status']=='submitted'
    funds=client.get('/api/budget',headers=requester).json()['remaining']
    assert funds==1500000-96000
    assert submit(client,requester,req).status_code==200
    assert client.get('/api/budget',headers=requester).json()['remaining']==funds

def test_revisions_invalidate_approval(client,requester,manager):
    req=create(client,requester)
    assert decision(client,manager,req).status_code==200
    r=client.post('/api/chat',headers=requester,json={'message':'Change quantity to 4','request_id':req['id'],'expected_version':1})
    assert r.status_code==200,r.text
    new=r.json()['request']
    assert new['version']==2 and new['status']=='pending_approval'
    assert 'approved_version' not in new['data']
    assert decision(client,manager,req).status_code==409
    assert submit(client,requester,new).status_code==409
    assert decision(client,manager,new).status_code==200
    assert submit(client,requester,new).status_code==200

def test_isolation(client,requester,manager):
    req=create(client,requester)
    other={'Authorization':'Bearer demo-colleague'}
    assert client.get('/api/requests/'+req['id'],headers=other).status_code==404
    assert client.get('/api/requests',headers=other).json()==[]
    assert submit(client,other,req).status_code==404
    assert client.get('/api/activity',headers=other).json()==[]
    assert client.get('/api/requests').status_code==401
    assert client.get('/api/requests',headers=manager).status_code==200

def test_stale_stock_rejects_without_partial_mutation(client,requester,manager):
    first=create(client,requester);second=create(client,requester)
    assert decision(client,manager,first).status_code==200
    assert decision(client,manager,second).status_code==200
    assert submit(client,requester,first).status_code==200
    with db() as con: before=catalogue(con)
    assert submit(client,requester,second).status_code==409
    with db() as con: assert before==catalogue(con)

def test_budget_missing_and_exceeded(client,requester,manager):
    req=create(client,requester,'5 developer laptops')
    assert req['status']=='needs_information'
    assert decision(client,manager,req).status_code==409
    response=client.post('/api/chat',headers=requester,json={'message':'budget 1000','request_id':req['id'],'expected_version':1})
    assert response.json()['request']['status']=='needs_information'

def test_reject_and_immutable_submit(client,requester,manager):
    req=create(client,requester)
    assert decision(client,manager,req,'reject').json()['status']=='rejected'
    assert submit(client,requester,req).status_code==409
    other=create(client,requester)
    decision(client,manager,other);submit(client,requester,other)
    assert client.put('/api/requests/'+other['id']+'?version=1',headers=requester,json={'items':[{'category':'mouse','quantity':1}],'budget':1000}).status_code==409

def test_readonly_actions_and_unsupported(client,requester):
    for message,kind in [('What is the supplier policy?','policy'),('Compare monitors','compare'),('Any spare keyboards in stock?','stock'),('buy 3 printers for 5000','clarification'),('Approve this purchase','clarification')]:
        r=client.post('/api/chat',headers=requester,json={'message':message})
        assert r.status_code==200,r.text
        assert r.json()['kind']==kind
    assert client.get('/api/requests',headers=requester).json()==[]

def test_structured_multiple_roles_and_constraints(client,requester):
    r=client.post('/api/requests',headers=requester,json={'items':[{'category':'laptop','role':'designer','quantity':2},{'category':'monitor','quantity':2}],'budget':200000,'max_days':1})
    assert r.status_code==200,r.text
    q=r.json()['request']['data']['quote']
    assert not q['ready']
    assert all(l['lead_days']<=1 for l in q['lines'])
    r=client.post('/api/requests',headers=requester,json={'items':[{'category':'phone','quantity':1}],'budget':1})
    assert r.status_code==422

def test_onboarding_and_status(client,requester):
    req=create(client,requester,'Onboard 3 developers and 2 designers within ₹5 lakh')
    assert len(req['data']['intent']['items'])==8
    assert sum(i['quantity'] for i in req['data']['intent']['items'])==20
    r=client.post('/api/chat',headers=requester,json={'message':'status '+req['id']})
    assert r.json()['request']['id']==req['id']

def test_unapproved_supplier_never_purchased(client,requester):
    req=create(client,requester,'20 developer laptops within ₹20 lakh')
    assert all(l['supplier']!='Unverified Outlet' for l in req['data']['quote']['lines'] if l['source']=='stock')

def test_enterprise_outage_no_request_created(client,requester,monkeypatch):
    import app.workflow as flow
    from fastapi import HTTPException
    async def fail(*args,**kwargs): raise HTTPException(503,'Simulated failure')
    monkeypatch.setattr(flow,'call_tool',fail)
    assert client.post('/api/chat',headers=requester,json={'message':'5 developer laptops within ₹3 lakh'}).status_code==503
    assert client.get('/api/requests',headers=requester).json()==[]

def test_persistent_approval_resume_after_restart(client,requester,manager):
    req=create(client,requester)
    # A second application lifespan opens a new saver against the same durable DB.
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as restarted:
        assert decision(restarted,manager,req).status_code==200
        assert submit(restarted,requester,req).status_code==200

def test_department_budget_revalidation(client,requester,manager):
    req=create(client,requester);decision(client,manager,req)
    with db() as con: con.execute('UPDATE budgets SET remaining=0 WHERE department=?',('Engineering',))
    assert submit(client,requester,req).status_code==409

def test_stale_revision_rejected(client,requester):
    req=create(client,requester)
    response=client.post('/api/chat',headers=requester,json={'message':'quantity 4','request_id':req['id'],'expected_version':99})
    assert response.status_code==409
