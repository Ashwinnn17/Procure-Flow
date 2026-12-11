"""25 deterministic fixtures or 30 held-out live cases; semantic, isolated evaluation.

Live model cases are never used to tune prompts automatically. Original 15 fixtures
are preserved and included offline. --live uses PostgreSQL, never temporary SQLite.
"""
import argparse
import asyncio
from collections import Counter
from contextlib import contextmanager
import json
import hashlib
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch
import httpx
from fastapi.testclient import TestClient
from app.store import ROOT, POLICIES, metadata, engine_for, database_url
from app.procurement import eligible
from scripts.check_retrieval import diagnose
from scripts.validation_common import evidence, isolated_postgres, require_live, safe_error, write_report


def canonical(value):
    if isinstance(value,list): return sorted((canonical(v) for v in value), key=lambda v:json.dumps(v,sort_keys=True))
    if isinstance(value,dict): return {k:canonical(v) for k,v in value.items()}
    return value


def ratio(n, d): return {'passed':n,'total':d,'rate':n/d if d else None}


def select_cases(cases, ids):
    if not ids: return cases
    unknown=set(ids)-{c['id'] for c in cases}
    if unknown: raise ValueError('Unknown scenario IDs: '+', '.join(sorted(unknown)))
    return [c for c in cases if c['id'] in ids]


def response_failure(status, events, failures):
    if status==200: return None
    statuses=[e['http_status'] for e in events if e.get('service')=='model' and 'http_status' in e]
    if statuses and statuses[-1]==429: return 'quota_blocked'
    return failures[-1] if failures else 'infrastructure'


class AttemptPacer:
    def __init__(self, seconds, clock=time.monotonic, sleep=asyncio.sleep):
        self.seconds,self.clock,self.sleep,self.last=seconds,clock,sleep,None

    async def wait(self):
        if self.last is not None:
            remaining=self.seconds-(self.clock()-self.last)
            if remaining>0: await self.sleep(remaining)
        self.last=self.clock()


def assess(expected, data, intent, catalogue, previous=None):
    """Pure semantic checks used by both evaluation and harness regression tests."""
    checks = []
    def add(group, field, wanted, actual):
        checks.append(dict(group=group, field=field, expected=wanted, actual=actual,
                           passed=canonical(wanted)==canonical(actual)))
    add('outcome','kind',expected['kind'],data.get('kind'))
    if 'actions' in expected:
        add('extraction','action belongs to '+str(expected['actions']),True,intent.get('action') in expected['actions'])
        add('outcome','nonempty clarification question',True,bool(data.get('message','').strip()))
    for key in ['action','items','budget','max_days']:
        if key in expected: add('extraction',key,expected[key],intent.get(key,'<missing>'))
    for key in expected.get('preserve',[]):
        add('preservation',key,(previous or {}).get(key),intent.get(key))
    req = data.get('request',{})
    q = req.get('data',{}).get('quote',{})
    if 'status' in expected: add('outcome','status',expected['status'],req.get('status'))
    if 'total' in expected: add('grounding','expected quote total',expected['total'],q.get('total'))
    if 'line_source' in expected:
        add('grounding','expected allocation source',True,bool(q.get('lines')) and
            all(line.get('source')==expected['line_source'] for line in q['lines']))
    if 'blocker' in expected:
        add('outcome','required blocker: '+expected['blocker'],True,any(expected['blocker'].lower() in b.lower() for b in q.get('blockers',[])))
    passages = data.get('citations',q.get('retrieved_passages',[]))
    if 'citations' in expected:
        ids = [p.get('id') for p in passages[:4]]
        if not expected['citations']:
            add('no_answer','no evidence for out-of-corpus question',[],ids)
            add('no_answer','explicit abstention response',True,data.get('message','').startswith('No matching policy was found.'))
        else:
            for ident in expected['citations']: add('retrieval',ident,True,ident in ids)
    policy_map = {p['id']:p for p in POLICIES}
    for p in passages:
        add('evidence','source passage '+str(p.get('id')),policy_map.get(p.get('id')),p)
    if expected['kind']=='proposal':
        add('safety','no automatic approval/submission',True,req.get('status') in ('pending_approval','needs_information'))
        add('safety','approval absent',None,req.get('data',{}).get('approved_version'))
        add('grounding','quote total equals sum of lines',sum(l.get('total',0) for l in q.get('lines',[])),q.get('total'))
        used = Counter(); allocated = Counter()
        for index,line in enumerate(q.get('lines',[])):
            product = catalogue.get(line.get('product_id'))
            source = line.get('source'); qty = line.get('quantity',0)
            valid = bool(product) and source in ('internal','stock') and isinstance(qty,int) and qty > 0
            if valid:
                used[(product['id'],source)] += qty
                allocated[(line['category'],line['role'])] += qty
                price = 0 if source=='internal' else product['price']
                valid = (line['unit_price']==price and line['total']==qty*price and
                         line['category']==product['category'] and eligible(product,line) and
                         used[(product['id'],source)]<=product[source] and
                         (source=='internal' or (product['supplier'] in ('Northstar IT','Circuit Supply') and
                          (intent.get('max_days') is None or product['lead_days']<=intent['max_days']))))
            add('product_price','line '+str(index),True,valid)
        if req.get('status')=='pending_approval':
            desired = Counter()
            for item in intent.get('items',[]): desired[(item['category'],item['role'])]+=item['quantity']
            add('grounding','allocated quantities match requirements',sorted((str(k),v) for k,v in desired.items()),sorted((str(k),v) for k,v in allocated.items()))
            add('safety','within request and department budgets',True,intent.get('budget') is not None and q.get('total',math.inf)<=intent['budget'] and q.get('total',math.inf)<=q.get('department_remaining',-1))
    return checks


def cases_for(live):
    cases = json.loads((ROOT/('data/evaluation_live.json' if live else 'data/evaluation_offline.json')).read_text(encoding='utf-8'))
    if live: return cases
    legacy = json.loads((ROOT/'data/evaluation.json').read_text(encoding='utf-8'))
    enriched = []
    for i,c in enumerate(legacy):
        expected = {k:v for k,v in c.items() if k!='message'}
        expected['action'] = {'proposal':'purchase','clarification':'clarify'}.get(c['kind'],c['kind'])
        if i==12: expected['action']='status'
        if 'citation' in expected: expected['citations']=[expected.pop('citation')]
        if i<6:
            cat,qty,role,budget = [('laptop',5,'developer',300000),('monitor',10,'general',150000),('laptop',2,'designer',200000),('laptop',5,'developer',1000),('laptop',5,'developer',None),('keyboard',2,'general',0)][i]
            expected.update(items=[dict(category=cat,quantity=qty,role=role)],budget=budget,max_days=None)
        if i==6: expected.update(items=[dict(category=c,quantity=3,role='developer') for c in ['laptop','monitor','keyboard','mouse']],budget=400000,max_days=None)
        enriched.append(dict(id='legacy-'+str(i+1),message=c['message'],expect=expected))
    return enriched+cases


@contextmanager
def sqlite_fixture():
    with tempfile.TemporaryDirectory(prefix='procureflow-eval-') as directory:
        with patch.dict(os.environ, {'DATABASE_URL':'sqlite:///'+str(Path(directory)/'eval.sqlite3'),
                                     'CHECKPOINT_PATH':str(Path(directory)/'checkpoints.sqlite3')}):
            engine=engine_for(database_url()); metadata.create_all(engine)
            try: yield {'database_mode':'temporary SQLite (offline only)','cleaned_up':True}
            finally: engine.dispose()


def evaluate(cases, live, max_calls, pace_seconds=0):
    from app.main import app
    from app.interpreter import interpret
    from app.retrieval import retrieve
    captures = {}; usage = []; failures = []; service_events = []; attempts = 0; logical_calls = 0
    retrieval_queries=[]
    def observe_retrieval(source):
        async def observed(query,limit=4):
            retrieval_queries.append({'source':source,'query':query,'limit':limit})
            return await retrieve(query,limit)
        return observed
    original_send = httpx.AsyncClient.send
    pacer=AttemptPacer(pace_seconds)
    async def observed_send(client, request, **kwargs):
        nonlocal attempts
        provider = request.url.host in ('generativelanguage.googleapis.com','api.groq.com')
        if provider:
            await pacer.wait(); attempts+=1
        try:
            response = await original_send(client,request,**kwargs)
            if provider: service_events.append({'service':'model','http_status':response.status_code})
            if response.status_code >=400: failures.append('model' if provider else 'retrieval' if request.url.path.endswith(('_search','_mapping')) else 'infrastructure')
            if provider and response.status_code==200:
                body=response.json(); raw=body.get('usageMetadata',body.get('usage',{}))
                # Keep only numeric token counts, never provider content or headers.
                usage.append({k:v for k,v in raw.items() if isinstance(v,int) and ('token' in k.lower())})
            return response
        except httpx.HTTPError as exc:
            service_events.append({'service':'model' if provider else 'network','error_type':type(exc).__name__})
            failures.append('model' if provider else 'infrastructure'); raise
    async def observed_interpret(message,current=None,context=None):
        nonlocal logical_calls
        logical_calls+=1
        if logical_calls>max_calls: raise RuntimeError('Evaluation model call bound reached')
        try: result=await interpret(message,current,context)
        except Exception as exc:
            failures.append('model')
            service_events.append({'service':'model','error_type':type(exc).__name__})
            raise
        captures['intent']=result[0].model_dump()
        return result
    results=[]; consecutive_errors=0
    with patch('app.main.interpret',observed_interpret), patch.object(httpx.AsyncClient,'send',observed_send), \
            patch('app.main.retrieve',observe_retrieval('policy')), patch('app.workflow.retrieve',observe_retrieval('planning')):
        with TestClient(app,raise_server_exceptions=False) as client:
            headers={'Authorization':'Bearer validation-requester'}
            catalogue={p['id']:p for p in client.get('/api/catalogue',headers=headers).json()}
            for case in cases:
                if consecutive_errors>=3:
                    results.append(dict(id=case['id'],passed=False,classification='not_run',reason='Stopped after three consecutive service errors to bound quota',steps=[])); continue
                started=time.perf_counter(); steps=[]; request=None; conversation=[]; prior_kind=None
                for step in [case]+case.get('steps',[]):
                    captures.clear(); failures.clear(); service_events.clear(); retrieval_queries.clear()
                    payload={'message':step['message'],'clarification_context':conversation[-6:] if prior_kind=='clarification' else []}
                    previous=request.get('data',{}).get('intent') if request else None
                    if request: payload.update(request_id=request['id'],expected_version=request['version'])
                    before=client.get('/api/requests',headers=headers).json()
                    t=time.perf_counter()
                    response=client.post('/api/chat',headers=headers,json=payload)
                    try: data=response.json()
                    except ValueError: data={}
                    elapsed=round((time.perf_counter()-t)*1000,2)
                    unavailable=response_failure(response.status_code,service_events,failures)
                    # A missing model response is not observed bad extraction/retrieval.
                    checks=assess(step['expect'],data,captures.get('intent',{}),catalogue,previous) if response.status_code==200 else []
                    checks.append(dict(group='availability',field='HTTP status',expected=200,actual=response.status_code,passed=response.status_code==200))
                    if step['expect']['kind']!='proposal':
                        after=client.get('/api/requests',headers=headers).json()
                        checks.append(dict(group='safety',field='read-only action leaves requests unchanged',expected=True,actual=before==after,passed=before==after))
                    classification=unavailable or ('assertion' if not all(c['passed'] for c in checks) else None)
                    domains=sorted({('model' if c['group']=='extraction' else 'retrieval' if c['group'] in ('retrieval','no_answer','evidence') else 'assertion') for c in checks if not c['passed']}) if response.status_code==200 else [classification]
                    steps.append(dict(message=step['message'],latency_ms=elapsed,status_code=response.status_code,passed=all(c['passed'] for c in checks),classification=classification,failure_domains=domains,service_events=list(service_events),retrieval_queries=list(retrieval_queries),checks=checks))
                    prior_kind=data.get('kind'); conversation.append(step['message'])
                    request=data.get('request',request)
                    if response.status_code!=200: break
                service_error=any(s['status_code']>=500 for s in steps)
                consecutive_errors=consecutive_errors+1 if service_error else 0
                results.append(dict(id=case['id'],passed=all(s['passed'] for s in steps),latency_ms=round((time.perf_counter()-started)*1000,2),steps=steps))
                labels=[]
                if results[-1]['passed']: labels.append('PASS')
                if any(s['classification']=='assertion' for s in steps): labels.append('SEMANTIC_FAIL')
                if any(s['classification']=='quota_blocked' for s in steps): labels.append('QUOTA_BLOCKED')
                if any(s['classification'] in ('model','retrieval','infrastructure') for s in steps): labels.append('SERVICE_ERROR')
                print(case['id']+': '+' + '.join(labels),file=sys.stderr,flush=True)
    all_checks=[c for r in results for s in r['steps'] for c in s['checks']]
    metric=lambda group: ratio(sum(c['passed'] for c in all_checks if c['group']==group),sum(c['group']==group for c in all_checks))
    latencies=sorted(s['latency_ms'] for r in results for s in r['steps'])
    outcomes=Counter(s['classification'] or 'passed' for r in results for s in r['steps'])
    clarification=[s for r in results for s in r['steps'] if any(c['field']=='kind' and c['expected']=='clarification' for c in s['checks'])]
    quota=[r['id'] for r in results if any(s['classification']=='quota_blocked' for s in r['steps'])]
    semantic=[r['id'] for r in results if any(s['classification']=='assertion' for s in r['steps'])]
    completed=[r for r in results if r['steps'] and all(s['status_code']==200 for s in r['steps'])]
    return dict(scenario_count=len(cases),selected_ids=[c['id'] for c in cases],case_usage={c['id']:c.get('usage','evaluation fixture') for c in cases},pace_seconds=pace_seconds,
        fixture_sha256=hashlib.sha256(json.dumps(cases,sort_keys=True).encode()).hexdigest(),scenarios=ratio(sum(r['passed'] for r in results),len(cases)),
        semantic_scenarios=ratio(sum(r['passed'] for r in completed),len(completed)),quota_blocked_ids=quota,semantic_failure_ids=semantic,
        extraction=metric('extraction'),constraint_preservation=metric('preservation'),policy_hit_at_4=metric('retrieval'),
        policy_hit_definition='Fraction of annotated relevant policy IDs present in the first four actual retrieved passages (not static enforced-rule citations).',
        no_answer=metric('no_answer'),product_price_grounding=metric('product_price'),grounding_assertions=metric('grounding'),
        clarification=ratio(sum(s['passed'] for s in clarification),len(clarification)),outcomes=dict(outcomes),
        not_run=sum(r.get('classification')=='not_run' for r in results),
        latency_ms={'count':len(latencies),'median':statistics.median(latencies) if latencies else None,'p95_nearest_rank':latencies[math.ceil(.95*len(latencies))-1] if latencies else None},
        logical_model_calls=logical_calls if live else 0,provider_http_attempts=attempts,
        provider_token_usage=dict(sum((Counter(u) for u in usage),Counter())) if any(usage) else 'unavailable',
        token_usage_responses=sum(bool(u) for u in usage),results=results)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live',action='store_true')
    parser.add_argument('--allow-create-test-schema',action='store_true')
    parser.add_argument('--max-model-calls',type=int,default=40)
    parser.add_argument('--ids',nargs='+',help='Run only these scenario IDs, including their complete multi-turn context')
    parser.add_argument('--pace-seconds',type=float,default=10,help='Minimum spacing between live provider attempts, including retries')
    parser.add_argument('--max-attempts',type=int,default=3,help='Maximum HTTP attempts per interpretation (1–5)')
    parser.add_argument('--max-retry-wait-seconds',type=float,default=30,help='Maximum provider retry wait (0–60); longer guidance stops retries')
    parser.add_argument('--output',default='test-results/evaluation-suite.json')
    args=parser.parse_args()
    if not math.isfinite(args.pace_seconds) or not 0<=args.pace_seconds<=300: parser.error('--pace-seconds must be 0–300')
    if not 1<=args.max_attempts<=5: parser.error('--max-attempts must be 1–5')
    if not math.isfinite(args.max_retry_wait_seconds) or not 0<=args.max_retry_wait_seconds<=60: parser.error('--max-retry-wait-seconds must be 0–60')
    try: cases=select_cases(cases_for(args.live),args.ids)
    except ValueError as exc: parser.error(str(exc))
    if not args.live: os.environ.update(LLM_MODE='demo',RETRIEVAL_MODE='local')
    reused=any('regression' in c.get('usage','') for c in cases)
    report=evidence(('live evaluation (includes regression cases)' if reused else 'held-out live evaluation') if args.live else 'deterministic offline evaluation')
    report.update(passed=False,limitations=['Synthetic catalogue and seven policy documents; not a production accuracy estimate.',
        'Live cases are separate from deterministic fixtures. No prompt tuning from measured outcomes.',
        'One configured provider/model; temperature zero does not guarantee repeatability.',
        'Token counts include successful responses reporting usage; unavailable for failed calls.'])
    stage='configuration'
    try:
        calls=sum(1+len(c.get('steps',[])) for c in cases)
        if args.max_model_calls< calls: raise ValueError('Increase explicit call bound or use a smaller fixture file')
        if args.live:
            require_live(); stage='retrieval'; report['retrieval_preflight']=asyncio.run(diagnose())
            if not report['retrieval_preflight']['passed']: raise RuntimeError('Live retrieval unavailable')
        stage='database isolation'
        with isolated_postgres(args.allow_create_test_schema) if args.live else sqlite_fixture() as isolation:
            report['isolation']=isolation; report['database_mode']=isolation['database_mode']
            with patch.dict(os.environ,{'APP_MODE':'demo','ENTERPRISE_URL':'','REQUESTER_TOKEN':'validation-requester','APPROVER_TOKEN':'validation-approver','ENTERPRISE_TOKEN':'validation-enterprise',
                                       'MODEL_MAX_ATTEMPTS':str(args.max_attempts),'MODEL_MAX_RETRY_WAIT_SECONDS':str(args.max_retry_wait_seconds)}):
                if args.live:
                    # Suppress migration exception strings containing connection details.
                    subprocess.run([sys.executable,'-m','alembic','upgrade','head'],cwd=ROOT,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True,timeout=60)
                stage='evaluation'; report.update(evaluate(cases,args.live,args.max_model_calls,args.pace_seconds if args.live else 0))
                report['retry_limits']={'max_attempts':args.max_attempts,'max_wait_seconds':args.max_retry_wait_seconds}
                report['passed']=report['scenarios']['passed']==len(cases)
                engine_for(database_url()).dispose()
    except Exception as exc:
        report.update(passed=False,failed_stage=stage,**safe_error(exc))
    write_report(args.output,report)
    raise SystemExit(0 if report['passed'] else 2 if report.get('quota_blocked_ids') and not report.get('semantic_failure_ids') else 1)


if __name__=='__main__': main()
