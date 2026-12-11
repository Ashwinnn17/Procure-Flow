"""Regression/calibration examples, deliberately not held-out evaluation."""
import json
import httpx
import pytest
from app.store import ROOT
from app.retrieval_relevance import topic_coverage
from app.retrieval import fuse_candidates

CASES=json.loads((ROOT/'data/retrieval_regression.json').read_text())


@pytest.mark.parametrize('case',CASES,ids=[c['id'] for c in CASES])
def test_topic_coverage_handles_unrelated_subjects_and_relevant_paraphrases(case):
    assert topic_coverage(case['query'])['passed']==bool(case['expected'])


def hit(ident,score):
    return {'_id':ident,'_score':score,'_source':{'id':ident,'text':'synthetic fixture','embedding':[1,0]}}


def test_rrf_rank_and_bm25_score_cannot_override_cosine_floor():
    bm25=[hit('irrelevant',1000),hit('relevant',1),hit('lexical-only',999)]
    vector=[hit('irrelevant',.635),hit('relevant',.75)]
    result=fuse_candidates(bm25,vector,{'passed':True})
    assert [v['source']['id'] for v in result]==['relevant']
    assert 'embedding' not in result[0]['source']
    assert fuse_candidates(bm25,vector,{'passed':False})==[]


def test_semantic_similarity_is_not_sufficient_for_unsupported_subject():
    # A shared word like approval can produce a strong vector score for an
    # unrelated subject; a high score is not permission to ignore that subject.
    candidates=[hit('POL-005',.95)]
    assert fuse_candidates(candidates,candidates,topic_coverage('Who approves employee vacation requests?'))==[]


def test_generic_question_framing_is_not_topic_evidence():
    assert not topic_coverage("What's the company's policy?")['passed']


@pytest.mark.asyncio
@pytest.mark.parametrize('category',['keyboard','mouse','monitor','dock'])
async def test_peripheral_planning_queries_scope_not_laptop_roles(monkeypatch,category):
    from app.workflow import policy_node
    calls=[]
    async def search(query,limit):
        calls.append((query,limit))
        return [{'id':'scope'}] if query==category+' equipment scope' else [{'id':'governance'}]
    monkeypatch.setattr('app.workflow.retrieve',search)
    result=await policy_node({'intent':{'items':[{'role':'designer','category':category}]}})
    assert calls==[(category+' equipment scope',2),('supplier budget approval inventory delivery',4)]
    assert [p['id'] for p in result['citations']]==['scope','governance']


@pytest.mark.asyncio
async def test_mixed_equipment_facets_survive_dedup_and_limit(monkeypatch):
    from app.workflow import policy_node
    async def search(query,limit):
        ids=(['laptop','shared'] if 'role standards' in query else
             ['scope','shared'] if 'equipment scope' in query else ['shared','governance','extra'])
        return [{'id':ident} for ident in ids][:limit]
    monkeypatch.setattr('app.workflow.retrieve',search)
    result=await policy_node({'intent':{'items':[{'role':'developer','category':'laptop'},
                                               {'role':'general','category':'keyboard'}]}})
    assert [p['id'] for p in result['citations']]==['laptop','scope','shared','governance']


def test_zero_budget_keyboard_proposal_uses_internal_inventory(client,requester):
    response=client.post('/api/chat',headers=requester,json={'message':'Purchase 3 keyboards for general staff within INR 0; use internal inventory first.'})
    assert response.status_code==200
    request=response.json()['request']
    quote=request['data']['quote']
    assert request['status']=='pending_approval'
    assert quote['ready'] and quote['total']==0 and quote['budget']==0
    assert sum(line['quantity'] for line in quote['lines'])==3
    assert all(line['category']=='keyboard' and line['source']=='internal' and line['unit_price']==0 for line in quote['lines'])
    assert 'POL-006' in [p['id'] for p in quote['retrieved_passages']]


@pytest.mark.asyncio
async def test_no_answer_api_returns_existing_message_and_no_mutation(client,requester,monkeypatch):
    from app.models import Intent
    from app.store import db
    async def policy(message,*args): return Intent(action='policy',question=message),'gemini'
    monkeypatch.setattr('app.main.interpret',policy)
    monkeypatch.setenv('RETRIEVAL_MODE','elasticsearch')
    monkeypatch.setenv('ELASTICSEARCH_INDEX','test-policies')
    monkeypatch.setenv('EMBEDDING_MODEL','test-encoder')
    monkeypatch.setattr('app.retrieval.embedding',lambda _: [1,0])
    def handle(request):
        if request.url.path.endswith('_mapping'):
            return httpx.Response(200,json={'test-policies':{'mappings':{'_meta':{'embedding_model':'test-encoder'},'properties':{'embedding':{'similarity':'cosine'}}}}})
        return httpx.Response(200,json={'hits':{'hits':[hit('POL-003',.9)]}})
    monkeypatch.setattr('app.retrieval.es_client',lambda:httpx.AsyncClient(base_url='https://test',transport=httpx.MockTransport(handle)))
    response=client.post('/api/chat',headers=requester,json={'message':'What does the company health insurance cover?'})
    assert response.status_code==200
    assert response.json()['citations']==[]
    assert response.json()['message']=='No matching policy was found. Please clarify the topic; no rule will be invented.'
    with db() as con:
        assert con.execute('SELECT COUNT(*) AS n FROM requests').fetchone()['n']==0
        assert con.execute('SELECT COUNT(*) AS n FROM audit').fetchone()['n']==0
