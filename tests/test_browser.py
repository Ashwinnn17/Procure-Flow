import time
from app import browser

ORIGIN = {'Origin': 'http://testserver'}

def login(client, identity='ashwin'):
    response = client.post('/api/session', json={'account_id': identity}, headers=ORIGIN)
    assert response.status_code == 200
    return {**ORIGIN, 'X-CSRF-Token': response.json()['csrf']}

def test_config_has_no_secrets_and_sessions_rotate(client, monkeypatch):
    monkeypatch.setenv('REQUESTER_TOKEN', 'private-requester-secret')
    config = client.get('/api/config')
    assert 'token' not in config.text and 'private-requester-secret' not in config.text
    headers = login(client)
    old = client.cookies.get(browser.COOKIE)
    assert client.get('/api/me').json()['id'] == 'ashwin'
    response = client.post('/api/session', json={'account_id': 'manager'}, headers=ORIGIN)
    cookie = response.headers['set-cookie'].lower()
    assert 'httponly' in cookie and 'samesite=strict' in cookie and 'max-age=3600' in cookie
    assert old not in browser._sessions
    assert client.get('/api/me').json()['role'] == 'approver'
    assert client.delete('/api/session', headers=headers).status_code == 403
    headers['X-CSRF-Token'] = response.json()['csrf']
    assert client.delete('/api/session', headers=headers).status_code == 200
    assert client.get('/api/me').status_code == 401

def test_csrf_origin_expiry_and_production(client, monkeypatch):
    assert client.post('/api/session', json={'account_id': 'ashwin'}).status_code == 403
    assert client.post('/api/session', json={'account_id': 'ashwin'}, headers={'Origin':'https://evil.example'}).status_code == 403
    headers = login(client)
    body = {'items':[{'category':'mouse','quantity':1}], 'budget':1000}
    assert client.post('/api/requests', json=body).status_code == 403
    assert client.post('/api/requests', json=body, headers={**headers,'Origin':'https://evil.example'}).status_code == 403
    browser._sessions[client.cookies.get(browser.COOKIE)]['expires'] = time.monotonic() - 1
    assert client.get('/api/session').status_code == 401
    login(client)
    monkeypatch.setenv('APP_MODE','production')
    assert client.get('/api/session').status_code == 401
    assert client.get('/api/config').json()['accounts'] == []
    assert client.post('/api/session', json={'account_id':'manager'}, headers=ORIGIN).status_code == 403

def test_browser_workflow_and_bearer_compatibility(client, requester):
    headers = login(client)
    assert client.post('/api/chat', headers=headers, json={'message':'hello'}).json()['kind'] == 'clarification'
    body = {'items':[{'category':'laptop','quantity':2,'role':'developer'}], 'budget':100000}
    req = client.post('/api/requests', headers=headers, json=body).json()['request']
    rid = req['id']
    assert client.post(f'/api/requests/{rid}/decision', headers=headers, json={'version':1,'decision':'approve'}).status_code == 403
    other = login(client,'priya')
    assert client.get(f'/api/requests/{rid}').status_code == 404
    assert client.get(f'/api/requests/{rid}',headers=requester).status_code == 200
    manager = login(client,'manager')
    assert client.post(f'/api/requests/{rid}/decision',headers=manager,json={'version':1,'decision':'approve'}).status_code == 200
    headers = login(client)
    revised = client.put(f'/api/requests/{rid}?version=1',headers=headers,json=body).json()['request']
    assert revised['version'] == 2 and revised['status'] == 'pending_approval'
    assert client.put(f'/api/requests/{rid}?version=1',headers=headers,json=body).status_code == 409
    assert client.post(f'/api/requests/{rid}/submit',headers=headers,json={'version':2}).status_code == 409
    manager = login(client,'manager')
    assert client.post(f'/api/requests/{rid}/decision',headers=manager,json={'version':1,'decision':'approve'}).status_code == 409
    assert client.post(f'/api/requests/{rid}/decision',headers=manager,json={'version':2,'decision':'approve'}).status_code == 200
    headers = login(client)
    assert client.post(f'/api/requests/{rid}/submit',headers=headers,json={'version':2}).json()['status'] == 'submitted'
