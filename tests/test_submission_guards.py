import json
from app.store import db
from test_workflow import create,decision,submit

def test_price_change_requires_new_approval(client,requester,manager):
    req=create(client,requester);decision(client,manager,req)
    with db() as con:
        row=con.execute('SELECT data FROM products WHERE id=?',('LP-101',)).fetchone()
        data=json.loads(row['data']);data['price']+=1000
        con.execute('UPDATE products SET data=? WHERE id=?',(json.dumps(data),'LP-101'))
    assert submit(client,requester,req).status_code==409
    assert client.get('/api/budget',headers=requester).json()['remaining']==1500000

def test_oversize_duplicate_categories_rejected(client,requester):
    response=client.post('/api/requests',headers=requester,json={'items':[{'category':'monitor','quantity':100},{'category':'monitor','quantity':1}],'budget':10000000})
    assert response.status_code==422
