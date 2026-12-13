from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
import httpx
import pytest
from app.provider_retry import retry_delay
from scripts.evaluate_suite import AttemptPacer, assess, cases_for, evaluate, response_failure, select_cases, sqlite_fixture


def response(status=429,headers=None,body=None):
    return httpx.Response(status,headers=headers,json=body or {},request=httpx.Request('POST','https://api.groq.com/test'))


def test_retry_guidance_and_wait_bound():
    assert retry_delay(response(headers={'Retry-After':'12'}),0,30)==12
    date=format_datetime(datetime.now(timezone.utc)+timedelta(seconds=20),usegmt=True)
    assert 18<=retry_delay(response(headers={'Retry-After':date}),0,30)<=20
    body={'error':{'details':[{'@type':'type.googleapis.com/google.rpc.RetryInfo','retryDelay':'15.5s'}]}}
    assert retry_delay(response(headers={'Retry-After':'2'},body=body),0,30)==15.5
    assert retry_delay(response(headers={'Retry-After':'120'}),0,30) is None
    assert retry_delay(response(headers={'Retry-After':'invalid'}),1,30)==1


@pytest.mark.asyncio
@pytest.mark.parametrize('wait,attempts,expected_calls,expected_delays', [('2',3,3,[2,2]),('120',3,1,[]),('2',1,1,[])])
async def test_interpreter_retries_are_bounded_and_honor_guidance(monkeypatch,wait,attempts,expected_calls,expected_delays):
    from app.interpreter import interpret
    monkeypatch.setenv('LLM_MODE','groq'); monkeypatch.setenv('GROQ_API_KEY','test'); monkeypatch.setenv('LLM_MODEL','test')
    monkeypatch.setenv('MODEL_MAX_ATTEMPTS',str(attempts)); monkeypatch.setenv('MODEL_MAX_RETRY_WAIT_SECONDS','30')
    calls=[]; delays=[]
    async def post(*args,**kwargs): calls.append(1); return response(headers={'Retry-After':wait})
    async def sleep(delay): delays.append(delay)
    monkeypatch.setattr(httpx.AsyncClient,'post',post)
    monkeypatch.setattr('app.interpreter.asyncio.sleep',sleep)
    with pytest.raises(RuntimeError): await interpret('Track my request')
    assert len(calls)==expected_calls and delays==expected_delays


@pytest.mark.asyncio
async def test_pacing_respects_elapsed_provider_waits():
    now=[0]; delays=[]
    async def sleep(delay): delays.append(delay); now[0]+=delay
    pacer=AttemptPacer(10,clock=lambda:now[0],sleep=sleep)
    await pacer.wait()
    now[0]=4; await pacer.wait()
    now[0]+=20; await pacer.wait()  # Retry-After already waited longer than pacing.
    await pacer.wait()
    assert delays==[6,10]


def test_selection_preserves_multiturn_scenario_and_rejects_unknown_ids():
    result=select_cases(cases_for(True),['live-multi-turn','live-status'])
    assert [c['id'] for c in result]==['live-multi-turn','live-status']
    assert len(result[0]['steps'])==1
    with pytest.raises(ValueError,match='Unknown scenario'): select_cases(cases_for(True),['typo'])


@pytest.mark.parametrize('source,passed',[('internal',True),('stock',False),(None,False)])
def test_expected_internal_allocation_is_checked_independently_of_total(source,passed):
    data={'kind':'proposal','request':{'data':{'quote':{'lines':[{'source':source,'quantity':3,'total':0}]}}}}
    checks=assess({'kind':'proposal','line_source':'internal'},data,{}, {})
    check=next(c for c in checks if c['field']=='expected allocation source')
    assert check['passed'] is passed


def test_only_exhausted_quota_is_blocked_not_recovered_retries():
    events=[{'service':'model','http_status':429}]
    assert response_failure(503,events,['model'])=='quota_blocked'
    assert response_failure(200,events+[{'service':'model','http_status':200}],[]) is None
    assert response_failure(503,[{'service':'model','http_status':503}],['model'])=='model'


@pytest.mark.parametrize('action,accepted',[('status',True),('clarify',True),('purchase',False),('policy',False)])
def test_status_without_reference_allows_both_safe_internal_actions(action,accepted):
    expected=next(c['expect'] for c in cases_for(True) if c['id']=='live-status')
    checks=assess(expected,{'kind':'clarification','message':'Provide the request reference.'},{'action':action},{})
    assert all(c['passed'] for c in checks) is accepted


def test_quota_reports_exclude_unobserved_semantics_and_stop_after_three_errors(monkeypatch):
    monkeypatch.setenv('LLM_MODE','groq'); monkeypatch.setenv('GROQ_API_KEY','test'); monkeypatch.setenv('LLM_MODEL','test')
    monkeypatch.setenv('APP_MODE','demo'); monkeypatch.setenv('RETRIEVAL_MODE','local'); monkeypatch.setenv('ENTERPRISE_URL','')
    monkeypatch.setenv('REQUESTER_TOKEN','validation-requester'); monkeypatch.setenv('MODEL_MAX_ATTEMPTS','2')
    monkeypatch.setenv('MODEL_MAX_RETRY_WAIT_SECONDS','0')
    original=httpx.AsyncClient.send
    async def send(client,request,**kwargs):
        if request.url.host=='api.groq.com': return response(headers={'Retry-After':'60'})
        assert request.url.host=='enterprise'  # Only in-process simulated enterprise transport.
        return await original(client,request,**kwargs)
    monkeypatch.setattr(httpx.AsyncClient,'send',send)
    cases=[{'id':'quota-'+str(i),'message':'Supplier policy?','expect':{'kind':'policy','action':'policy','citations':['POL-001']}} for i in range(4)]
    with sqlite_fixture():
        result=evaluate(cases,True,4)
        from app.store import db
        with db() as con:
            assert con.execute('SELECT COUNT(*) AS n FROM requests').fetchone()['n']==0
            assert con.execute('SELECT COUNT(*) AS n FROM audit').fetchone()['n']==0
    assert result['quota_blocked_ids']==['quota-0','quota-1','quota-2']
    assert result['semantic_failure_ids']==[]
    assert result['extraction']['total']==result['policy_hit_at_4']['total']==0
    assert result['not_run']==1 and result['provider_http_attempts']==3
