import httpx
import pytest
from app import retrieval

def test_es_client_expands_ca_and_preserves_verified_basic_auth(monkeypatch, tmp_path):
    import ssl
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('ELASTICSEARCH_URL', 'https://localhost:9200')
    monkeypatch.setenv('ELASTICSEARCH_USERNAME', 'elastic')
    monkeypatch.setenv('ELASTICSEARCH_PASSWORD', 'test-only-password')
    monkeypatch.delenv('ELASTICSEARCH_API_KEY', raising=False)
    monkeypatch.setenv('ELASTICSEARCH_CA_CERT', '~/certs/http_ca.crt')
    context = ssl.create_default_context()
    seen = {}
    def create_context(*, cafile):
        seen['cafile'] = cafile
        return context
    def client(**kwargs):
        seen.update(kwargs)
        return kwargs
    monkeypatch.setattr(ssl, 'create_default_context', create_context)
    monkeypatch.setattr(httpx, 'AsyncClient', client)
    retrieval.es_client()
    assert seen['cafile'] == str(tmp_path / 'certs/http_ca.crt')
    assert seen['base_url'] == 'https://localhost:9200'
    assert seen['auth'] == ('elastic', 'test-only-password')
    assert seen['verify'] is context
    assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED

@pytest.mark.asyncio
async def test_es_hybrid_contract_and_fusion(monkeypatch):
    monkeypatch.setenv('RETRIEVAL_MODE','elasticsearch')
    monkeypatch.setenv('ELASTICSEARCH_INDEX','test-policies')
    monkeypatch.setattr(retrieval,'embedding',lambda text:[0.1,0.2,0.3])
    calls=[]
    def handler(req):
        calls.append(req)
        if req.url.path.endswith('_mapping'):
            return httpx.Response(200,json={'test-policies':{'mappings':{'_meta':{'embedding_model':'sentence-transformers/all-MiniLM-L6-v2'},'properties':{'embedding':{'similarity':'cosine'}}}}})
        return httpx.Response(200,json={'hits':{'hits':[{'_id':'POL-001','_score':0.8,'_source':{'id':'POL-001','title':'Suppliers','text':'Use approved suppliers','embedding':[1,2,3]}}]}})
    monkeypatch.setattr(retrieval,'es_client',lambda:httpx.AsyncClient(base_url='http://test',transport=httpx.MockTransport(handler)))
    result=await retrieval.retrieve('approved suppliers')
    assert len(calls)==3 and len(result)==1 and 'embedding' not in result[0]
    import json
    assert any('knn' in json.loads(c.content) for c in calls if c.method=='POST')

@pytest.mark.asyncio
async def test_es_failure_no_silent_fallback(monkeypatch):
    from fastapi import HTTPException
    monkeypatch.setenv('RETRIEVAL_MODE','elasticsearch')
    monkeypatch.setattr(retrieval,'embedding',lambda text:[1,2])
    monkeypatch.setattr(retrieval,'es_client',lambda:httpx.AsyncClient(base_url='http://test',transport=httpx.MockTransport(lambda r:httpx.Response(503))))
    with pytest.raises(HTTPException) as error: await retrieval.retrieve('budget')
    assert error.value.status_code==503
