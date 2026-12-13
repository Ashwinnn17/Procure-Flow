"""Offline-model API checks against a disposable PostgreSQL schema only."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
import subprocess
import sys
from unittest.mock import patch
from fastapi.testclient import TestClient
from app.store import ROOT, db, init_db, engine_for, database_url, save_request
from scripts.validation_common import evidence, isolated_postgres, safe_error, write_report

PAYLOAD={'items':[{'category':'keyboard','quantity':3,'role':'general'}],'budget':0}


def worker(key):
    from app.main import app
    headers={'Authorization':'Bearer demo-requester','Idempotency-Key':key}
    with TestClient(app) as client:
        response=client.post('/api/requests',headers=headers,json=PAYLOAD)
        assert response.status_code==200,'Creation failed'
        changed=client.post('/api/requests',headers=headers,json={**PAYLOAD,'budget':1})
        assert changed.status_code==409,'Payload mismatch not rejected'
        print(json.dumps(response.json()))


def invoke(key):
    result=subprocess.run([sys.executable,'-m','scripts.check_idempotency','--worker',key],cwd=ROOT,capture_output=True,text=True,timeout=60)
    if result.returncode: raise RuntimeError('Isolated worker failed')
    return json.loads(result.stdout)


def migrate(revision):
    result=subprocess.run([sys.executable,'-m','alembic','upgrade',revision],cwd=ROOT,capture_output=True,timeout=60)
    if result.returncode: raise RuntimeError('Isolated migration failed')


def existing_rows():
    with db() as con:
        return {table:sorted(json.dumps(dict(row),sort_keys=True,default=str) for row in con.execute('SELECT * FROM '+table))
                for table in ['products','budgets','requests','audit','runs']}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--allow-create-test-schema',action='store_true')
    parser.add_argument('--worker',help=argparse.SUPPRESS)
    parser.add_argument('--output',default='test-results/idempotency-postgres.json')
    args=parser.parse_args()
    if args.worker:
        # Only the authorized parent may invoke a worker with an isolated URL.
        from sqlalchemy.engine import make_url
        options=make_url(database_url()).query.get('options','')
        if not options.startswith('-csearch_path=pf_validation_'): raise ValueError('Isolated schema required')
        worker(args.worker)
        return
    report=evidence('Creation idempotency: isolated PostgreSQL, offline interpreter')
    report['passed']=False
    try:
        with isolated_postgres(args.allow_create_test_schema) as isolation:
            report['isolation']=isolation
            report['database_mode']='PostgreSQL isolated schema on configured server'
            with patch.dict(os.environ,{'LLM_MODE':'demo','RETRIEVAL_MODE':'local','APP_MODE':'demo','ENTERPRISE_URL':'',
                                       'REQUESTER_TOKEN':'demo-requester','SECOND_REQUESTER_TOKEN':'demo-colleague','APPROVER_TOKEN':'demo-approver'}):
                report['provider']='demo'; report['model']=None; report['retrieval_mode']='local'
                migrate('0001')
                init_db()
                with db() as con:
                    save_request(con,dict(id='EXISTING-TEST',owner='fixture',department='Engineering',version=7,status='submitted',data={}))
                engine=engine_for(database_url())
                before=existing_rows()
                migrate('head')
                report['migration_preserved_existing_rows']=before==existing_rows()
                first=invoke('restart')
                restarted=invoke('restart')  # Independent Python process and saver.
                with ThreadPoolExecutor(max_workers=2) as pool:
                    concurrent=list(pool.map(invoke,['concurrent','concurrent']))
                with db() as con:
                    counts={name:con.execute('SELECT count(*) AS n FROM '+name).fetchone()['n'] for name in ['requests','audit','creation_operations']}
                report['checks']={'restart_exact_replay':first==restarted,
                                  'concurrent_process_replay':concurrent[0]==concurrent[1],
                                  'one_proposal_per_operation':counts=={'requests':3,'audit':2,'creation_operations':2},
                                  'migration_preserved_existing_rows':report['migration_preserved_existing_rows']}
                report['passed']=all(report['checks'].values())
                engine.dispose()
    except Exception as exc: report.update(passed=False,**safe_error(exc))
    write_report(args.output,report)
    raise SystemExit(0 if report['passed'] else 1)


if __name__=='__main__': main()
