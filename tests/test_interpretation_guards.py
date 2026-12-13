import json
import os
import sqlite3
import httpx
import pytest
from app.interpreter import demo_parse, interpret
from app.models import Intent
from app.requirements import user_context, validate_requirements
from app.store import db


def item(category='laptop',quantity=5,role='developer'):
    return dict(category=category,quantity=quantity,role=role)


def plan(items=None,budget=300000,max_days=None):
    return Intent(action='purchase',items=items or [item()],budget=budget,max_days=max_days)


def snapshot():
    with db() as con:
        rows={t:[dict(r) for r in con.execute('SELECT * FROM '+t)] for t in ['requests','audit','products','budgets']}
    with sqlite3.connect(os.environ['CHECKPOINT_PATH']) as con:
        rows['checkpoints']=con.execute('SELECT * FROM checkpoints').fetchall()
    return rows


def test_legacy_assistant_examples_never_become_requirements():
    text='Clarification context:\nuser: hello\nassistant: Try 5 developer laptops within INR 300000.\nOr onboard 3 designers within INR 500000.\nLatest user reply: I need 2 keyboards within INR 0'
    result=demo_parse(text)
    assert result.action=='purchase' and result.budget==0
    assert [i.model_dump() for i in result.items]==[item('keyboard',2,'general')]
    assert user_context(text)[1]==['hello']


def test_latest_revision_uses_stored_intent_not_assistant_or_stale_context():
    current={'items':[item('laptop',4),item('monitor',2)],'budget':300000,'max_days':7}
    text='Clarification context:\nuser: quantity 5\nassistant: Please clarify the approval policy. For example 7 designer laptops.\nLatest user reply: Change to 3 developer laptops'
    result=demo_parse(text,current)
    assert result.action=='purchase' and result.budget==300000 and result.max_days==7
    assert {(i.category,i.role):i.quantity for i in result.items}=={('laptop','developer'):3,('monitor','developer'):2}


@pytest.mark.parametrize('message',[
    'Buy 5 developer laptops by next Friday within INR 300000',
    'Buy five developer laptops delivered tomorrow within INR 300000',
    'Buy 5 developer laptops by 2027-01-15 within INR 300000',
    'Buy 5 developer laptops delivered on 15 January within INR 300000',
])
def test_absolute_dates_are_rejected_even_when_model_omits_them(message):
    assert validate_requirements(plan(),message).action=='clarify'


@pytest.mark.parametrize('message',[
    'We need developer laptops within INR 200000',
    'Purchase monitors with a budget of INR 40000 and delivery in 5 days',
    'Get 2 laptops and keyboards within INR 300000',
])
def test_prices_delivery_days_and_partial_counts_do_not_supply_missing_quantities(message):
    assert validate_requirements(plan(),message).action=='clarify'


def test_anaphoric_reply_uses_only_user_supplied_equipment_and_count():
    actual=plan([item(quantity=4)],budget=200000,max_days=5)
    result=validate_requirements(actual,'We need 4 of them, delivered within 5 days.',
        context=['We need developer laptops within INR 200000.'])
    assert result.action=='purchase'
    assert validate_requirements(plan(), 'We need 4 of them.',context=['We need developer laptops and monitors.']).action=='clarify'


def test_multi_role_same_category_is_not_a_unique_quantity_target():
    current={'items':[item(),item(quantity=2,role='designer')],'budget':300000,'max_days':7}
    assert validate_requirements(plan([item(quantity=4)],max_days=7), 'Change laptop quantity to 4',current).action=='clarify'
    revised=plan([item(quantity=3),item(quantity=2,role='designer')],max_days=7)
    assert validate_requirements(revised,'Change to 3 developer laptops',current).action=='purchase'


@pytest.mark.parametrize('intent,message',[
    (plan([item('keyboard',2,'general')]),'I need 2 keyboards within INR 0'),
    (plan(),'I need 5 developer laptops'),
    (plan(max_days=None),'Buy 5 developer laptops within INR 300000 in 7 days'),
])
def test_model_cannot_invent_budget_or_drop_explicit_delivery(intent,message):
    assert validate_requirements(intent,message).action=='clarify'


@pytest.mark.parametrize('message', ['Change the quantity to 4','Set quantity to four','Make it 4 of them'])
def test_ambiguous_revisions_fail_closed(message):
    current={'items':[item(),item('monitor',2,'general')],'budget':300000,'max_days':7}
    assert validate_requirements(plan(),message,current).action=='clarify'


def test_budget_and_delivery_are_preserved_for_quantity_only_revision():
    current={'items':[item()],'budget':300000,'max_days':7}
    assert validate_requirements(plan([item(quantity=4)],budget=1,max_days=7),'quantity 4',current).action=='clarify'
    assert validate_requirements(plan([item(quantity=4)],max_days=None),'quantity 4',current).action=='clarify'
    assert validate_requirements(plan([item(quantity=4)],max_days=7),'quantity 4',current).action=='purchase'


@pytest.mark.parametrize('message', ['I need developer laptops within INR 300000','Buy 5 developer laptops delivered next Tuesday within INR 300000'])
def test_api_validates_before_persistence_even_if_interpreter_is_unsafe(client,requester,monkeypatch,message):
    async def unsafe(*args): return plan(),'gemini'
    monkeypatch.setattr('app.main.interpret',unsafe)
    before=snapshot()
    response=client.post('/api/chat',headers=requester,json={'message':message})
    assert response.status_code==200 and response.json()['kind']=='clarification'
    assert 'request' not in response.json() and snapshot()==before


def test_ambiguous_revision_preserves_approval_audit_and_checkpoint(client,requester,manager,monkeypatch):
    request=client.post('/api/requests',headers=requester,json={'items':[item(),item('monitor',2,'general')],'budget':300000,'max_days':7}).json()['request']
    assert client.post('/api/requests/'+request['id']+'/decision',headers=manager,json={'version':1,'decision':'approve'}).status_code==200
    async def unsafe(*args): return plan([item(quantity=4),item('monitor',4,'general')],max_days=7),'gemini'
    monkeypatch.setattr('app.main.interpret',unsafe)
    before=snapshot()
    response=client.post('/api/chat',headers=requester,json={'message':'Change the quantity to 4','request_id':request['id'],'expected_version':1})
    assert response.json()['kind']=='clarification' and snapshot()==before


def test_missing_quantity_then_explicit_reply_creates_only_one_grounded_proposal(client,requester,monkeypatch):
    first='We need developer laptops within INR 200000.'
    async def unsafe(message,*args):
        return (plan([item(quantity=4)],budget=200000,max_days=5) if '4 of them' in message else plan(budget=200000)),'gemini'
    monkeypatch.setattr('app.main.interpret',unsafe)
    before=snapshot()
    response=client.post('/api/chat',headers=requester,json={'message':first})
    assert response.json()['kind']=='clarification' and snapshot()==before
    response=client.post('/api/chat',headers=requester,json={'message':'We need 4 of them, delivered within 5 days.','clarification_context':[first]})
    request=response.json()['request']
    assert request['status']=='pending_approval'
    assert request['data']['intent']=={'items':[item(quantity=4)],'budget':200000,'max_days':5}
    assert request['data']['quote']['total']==48000
    assert len(client.get('/api/requests',headers=requester).json())==1


@pytest.mark.asyncio
@pytest.mark.parametrize('provider',['gemini','groq'])
async def test_provider_sees_user_context_only_and_missing_quantity_is_guarded(monkeypatch,provider):
    monkeypatch.setenv('LLM_MODE',provider); monkeypatch.setenv('LLM_MODEL','test')
    monkeypatch.setenv('GEMINI_API_KEY','test'); monkeypatch.setenv('GROQ_API_KEY','test')
    async def post(self,url,**kwargs):
        assert 'ASSISTANT_EXAMPLE' not in json.dumps(kwargs['json'])
        output=plan().model_dump_json()
        body={'candidates':[{'content':{'parts':[{'text':output}]}}]} if provider=='gemini' else {'choices':[{'message':{'content':output}}]}
        return httpx.Response(200,json=body,request=httpx.Request('POST',url))
    monkeypatch.setattr(httpx.AsyncClient,'post',post)
    result,_=await interpret('Clarification context:\nuser: hello\nassistant: ASSISTANT_EXAMPLE: 5 developer laptops within INR 300000\nLatest user reply: I need developer laptops within INR 300000')
    assert result.action=='clarify'


def test_context_contract_rejects_oversized_or_non_user_payloads(client,requester):
    assert client.post('/api/chat',headers=requester,json={'message':'hello','clarification_context':[{'role':'assistant','text':'5 laptops'}]}).status_code==422
    assert client.post('/api/chat',headers=requester,json={'message':'hello','clarification_context':['x'*4000]}).status_code==422
