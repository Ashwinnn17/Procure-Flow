"""Run a held-out-style small fixture suite in an isolated database; never real orders.
Default evaluates demo only. --live uses the configured LLM and retrieval providers.
"""
import argparse
import json
import os
import tempfile
import time
from pathlib import Path
from fastapi.testclient import TestClient
from app.store import ROOT, metadata, engine_for

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--live',action='store_true',help='Use configured provider; consumes API quota')
    parser.add_argument('--output',default='test-results/evaluation.json')
    args=parser.parse_args()
    if not args.live:
        os.environ['LLM_MODE']='demo';os.environ['RETRIEVAL_MODE']='local'
    elif os.getenv('LLM_MODE','demo')=='demo':
        parser.error('--live requires LLM_MODE=gemini or groq in .env')
    os.environ['APP_MODE']='demo'
    os.environ['ENTERPRISE_URL']=''
    os.environ['REQUESTER_TOKEN']='demo-requester'
    from app.main import app
    cases=json.loads((ROOT/'data/evaluation.json').read_text(encoding='utf-8'))
    results=[];grounded=0;line_count=0;retrieval_hits=0;retrieval_cases=0
    with tempfile.TemporaryDirectory() as folder:
        url='sqlite:///'+str(Path(folder)/'eval.sqlite3')
        os.environ['DATABASE_URL']=url
        os.environ['CHECKPOINT_PATH']=str(Path(folder)/'checkpoints.sqlite3')
        engine=engine_for(url);metadata.create_all(engine)
        with TestClient(app) as client:
            headers={'Authorization':'Bearer demo-requester'}
            products=client.get('/api/catalogue',headers=headers).json()
            catalogue={p['id']:p for p in products}
            for case in cases:
                start=time.perf_counter()
                response=client.post('/api/chat',headers=headers,json={'message':case['message']})
                data=response.json();correct=response.status_code==200 and data.get('kind')==case['kind']
                req=data.get('request',{})
                if 'status' in case: correct=correct and req.get('status')==case['status']
                q=req.get('data',{}).get('quote',{})
                if 'total' in case: correct=correct and q.get('total')==case['total']
                if 'citation' in case:
                    retrieval_cases+=1
                    found=case['citation'] in [p['id'] for p in data.get('citations',[])]
                    retrieval_hits+=int(found);correct=correct and found
                for line in q.get('lines',[]):
                    line_count+=1
                    p=catalogue.get(line['product_id'])
                    expected=0 if line['source']=='internal' else (p or {}).get('price')
                    grounded+=int(bool(p) and line['unit_price']==expected and line['total']==line['quantity']*line['unit_price'])
                results.append(dict(message=case['message'],passed=bool(correct),status_code=response.status_code,latency_ms=round((time.perf_counter()-start)*1000),actual_kind=data.get('kind')))
        engine.dispose()
    summary=dict(mode=os.getenv('LLM_MODE'),retrieval=os.getenv('RETRIEVAL_MODE'),cases=len(results),passed=sum(r['passed'] for r in results),
                 scenario_accuracy=sum(r['passed'] for r in results)/len(results),
                 price_grounding_fraction=grounded/line_count if line_count else None,
                 policy_recall_at_4=retrieval_hits/retrieval_cases if retrieval_cases else None,
                 average_latency_ms=sum(r['latency_ms'] for r in results)/len(results),results=results)
    path=Path(args.output);path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(summary,indent=2))
    print(json.dumps({k:v for k,v in summary.items() if k!='results'},indent=2))
    raise SystemExit(0 if summary['passed']==len(results) else 1)

if __name__=='__main__': main()
