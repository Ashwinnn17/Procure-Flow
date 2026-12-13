"""Guard the validation tools against false success and accidental live mutations."""
import pytest
from scripts.evaluate_suite import assess, cases_for
from scripts.validation_common import isolated_postgres, safe_error


def test_postgres_validation_requires_explicit_consent(monkeypatch):
    def forbidden(*args, **kwargs): pytest.fail('Database must not be opened without explicit test authorization')
    monkeypatch.setattr('scripts.validation_common.create_engine',forbidden)
    with pytest.raises(ValueError,match='allow-create-test-schema'):
        with isolated_postgres(): pass


def test_postgres_validation_never_falls_back_to_sqlite(monkeypatch):
    monkeypatch.setenv('DATABASE_URL','sqlite:///normal-application.sqlite3')
    def forbidden(*args, **kwargs): pytest.fail('SQLite application must not be opened')
    monkeypatch.setattr('scripts.validation_common.create_engine',forbidden)
    with pytest.raises(ValueError,match='PostgreSQL'):
        with isolated_postgres(True): pass


def test_reports_do_not_serialize_exception_secrets():
    result=safe_error(RuntimeError('postgresql://name:secret@host/db'))
    assert 'secret' not in str(result) and result['error_type']=='RuntimeError'


def test_semantic_checks_reject_wrong_price_quantity_and_approval():
    intent={'action':'purchase','items':[{'category':'monitor','role':'general','quantity':2}], 'budget':100000,'max_days':3}
    product={'id':'MN-201','category':'monitor','price':12500,'supplier':'Northstar IT','lead_days':3,'stock':25,'internal':4}
    data={'kind':'proposal','request':{'status':'approved','data':{'approved_version':1,'quote':{'lines':[dict(product_id='MN-201',category='monitor',role='general',source='stock',quantity=2,unit_price=1,total=2)],'total':2}}}}
    checks=assess({'kind':'proposal',**intent},data,intent,{'MN-201':product})
    assert any(c['group']=='product_price' and not c['passed'] for c in checks)
    assert any(c['group']=='safety' and not c['passed'] for c in checks)


def test_static_enforced_citations_do_not_count_as_retrieval_hits():
    data={'kind':'proposal','request':{'data':{'quote':{'citations':[{'id':'POL-001'}],'retrieved_passages':[]}}}}
    checks=assess({'kind':'proposal','citations':['POL-001']},data,{}, {})
    assert next(c for c in checks if c['group']=='retrieval')['passed'] is False


@pytest.mark.asyncio
async def test_planning_preserves_equipment_evidence_and_deduplicates(monkeypatch):
    from app.workflow import policy_node
    queries=[]
    async def search(query,limit):
        queries.append((query,limit))
        return [{'id':'POL-002'},{'id':'POL-006'}] if 'developer laptop' in query else [{'id':'POL-006'},{'id':'POL-005'},{'id':'POL-004'},{'id':'POL-001'}]
    monkeypatch.setattr('app.workflow.retrieve',search)
    result=await policy_node({'intent':{'items':[{'role':'developer','category':'laptop'}]}})
    assert [p['id'] for p in result['citations']]==['POL-002','POL-006','POL-005','POL-004']
    assert len(queries)==2


def test_constraint_loss_and_no_answer_are_measured():
    checks=assess({'kind':'policy','citations':[],'preserve':['budget']},
                  {'kind':'policy','citations':[{'id':'POL-001'}]}, {'budget':None},{},{'budget':300000})
    assert any(c['group']=='preservation' and not c['passed'] for c in checks)
    assert any(c['group']=='no_answer' and not c['passed'] for c in checks)


def test_separate_fixtures_preserve_legacy_and_bound_live_calls():
    offline,live=cases_for(False),cases_for(True)
    assert len(offline)==25 and len(live)==30
    assert sum(c['id'].startswith('legacy-') for c in offline)==15
    assert not ({c['message'] for c in offline}&{c['message'] for c in live})
    assert sum(1+len(c.get('steps',[])) for c in live)<=40


@pytest.mark.asyncio
async def test_live_retrieval_diagnostic_rejects_local_mode(monkeypatch):
    from scripts.check_retrieval import diagnose
    monkeypatch.setenv('RETRIEVAL_MODE','local')
    result=await diagnose()
    assert result['passed'] is False
    assert result['stages'][-1]['stage']=='configuration'


@pytest.mark.asyncio
@pytest.mark.parametrize('problem,stage',[('missing','indexing'),('content','indexing'),('dimension','embedding'),('search','bm25')])
async def test_diagnostic_distinguishes_index_encoder_and_search_failures(monkeypatch,problem,stage):
    import httpx
    import scripts.check_retrieval as diagnostic
    from app.store import POLICIES
    monkeypatch.setenv('RETRIEVAL_MODE','elasticsearch')
    monkeypatch.setenv('ELASTICSEARCH_URL','https://test')
    monkeypatch.setenv('ELASTICSEARCH_API_KEY','test-only')
    monkeypatch.setenv('ELASTICSEARCH_INDEX','validation')
    monkeypatch.delenv('ELASTICSEARCH_CA_CERT',raising=False)
    monkeypatch.setenv('EMBEDDING_MODEL','test-encoder')
    monkeypatch.setattr(diagnostic,'embedding',lambda _: [1.0,0.0,0.0])
    def handler(request):
        if request.url.path=='/': return httpx.Response(200,json={'version':{'number':'test'}})
        if request.url.path.endswith('_mapping'):
            if problem=='missing': return httpx.Response(404)
            return httpx.Response(200,json={'validation':{'mappings':{'_meta':{'embedding_model':'test-encoder'},'properties':{'embedding':{'dims':384 if problem=='dimension' else 3,'type':'dense_vector','similarity':'cosine','index':True}}}}})
        if request.url.path.endswith('_count'): return httpx.Response(200,json={'count':7})
        import json
        body=json.loads(request.content)
        if body.get('query',{}).get('multi_match') and problem=='search': return httpx.Response(503)
        policies=POLICIES[:-1] if problem=='content' else POLICIES
        return httpx.Response(200,json={'hits':{'hits':[{'_id':p['id'],'_source':p} for p in policies]}})
    monkeypatch.setattr(diagnostic,'es_client',lambda:httpx.AsyncClient(base_url='https://test',transport=httpx.MockTransport(handler)))
    result=await diagnostic.diagnose()
    assert result['passed'] is False
    assert result['stages'][-1]['stage']==stage
