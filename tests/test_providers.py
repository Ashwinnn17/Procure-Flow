import json
import httpx
import pytest
from app.interpreter import interpret

@pytest.mark.asyncio
@pytest.mark.parametrize('provider',['gemini','groq'])
async def test_provider_contract(monkeypatch,provider):
    monkeypatch.setenv('LLM_MODE',provider);monkeypatch.setenv('LLM_MODEL','test-model')
    monkeypatch.setenv('GEMINI_API_KEY','test');monkeypatch.setenv('GROQ_API_KEY','test')
    output=json.dumps({'action':'purchase','items':[{'category':'monitor','quantity':5,'role':'general'}],'budget':100000,'max_days':None,'question':'','reference':None})
    async def post(self,url,**kwargs):
        payload=kwargs['json']
        assert 'responseJsonSchema' in payload.get('generationConfig',{}) or 'response_format' in payload
        body={'candidates':[{'content':{'parts':[{'text':output}]}}]} if provider=='gemini' else {'choices':[{'message':{'content':output}}]}
        return httpx.Response(200,json=body,request=httpx.Request('POST',url))
    monkeypatch.setattr(httpx.AsyncClient,'post',post)
    intent,mode=await interpret('Five monitors under 100000')
    assert intent.items[0].quantity==5 and mode==provider

@pytest.mark.asyncio
async def test_model_malformed_output_fails_closed(monkeypatch):
    monkeypatch.setenv('LLM_MODE','groq');monkeypatch.setenv('LLM_MODEL','test');monkeypatch.setenv('GROQ_API_KEY','test')
    async def post(self,url,**kwargs):
        return httpx.Response(200,json={'choices':[{'message':{'content':'not JSON'}}]},request=httpx.Request('POST',url))
    monkeypatch.setattr(httpx.AsyncClient,'post',post)
    with pytest.raises(RuntimeError): await interpret('Buy something')
