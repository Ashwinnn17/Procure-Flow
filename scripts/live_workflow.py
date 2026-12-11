"""Compiled React/live model/Elasticsearch/PostgreSQL smoke; simulated orders only."""
import argparse
import asyncio
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
import httpx
from sqlalchemy import text
from app.store import ROOT, engine_for, database_url
from scripts.check_retrieval import diagnose
from scripts.validation_common import evidence, isolated_postgres, require_live, safe_error, write_report


class Service:
    """Own the bound socket and child process; never kill by port or process name."""
    def __init__(self, app, env, folder):
        self.app, self.env = app, env
        self.socket = socket.socket()
        self.socket.bind(('127.0.0.1', 0)); self.socket.listen(128)
        self.url = 'http://127.0.0.1:'+str(self.socket.getsockname()[1])
        self.log = open(Path(folder)/(app.split('.')[1]+'.log'), 'wb')
        self.process = None

    def start(self, path, headers=None):
        self.process = subprocess.Popen([sys.executable,'-m','uvicorn',self.app,'--fd',str(self.socket.fileno()),'--no-access-log'],
            pass_fds=(self.socket.fileno(),), env=self.env, cwd=ROOT, stdout=self.log, stderr=self.log)
        deadline = time.monotonic()+90
        with httpx.Client(trust_env=False, timeout=1) as client:
            while time.monotonic() < deadline:
                if self.process.poll() is not None: raise RuntimeError('Isolated service exited during startup')
                try:
                    if client.get(self.url+path, headers=headers).status_code == 200: return
                except httpx.HTTPError: pass
                time.sleep(0.2)
        raise TimeoutError('Isolated service startup timed out')

    def stop(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try: self.process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.process.kill(); self.process.wait(timeout=10)

    def close(self):
        self.stop(); self.socket.close(); self.log.close()


def browser_phase(phase,result_path,env,log):
    process=subprocess.Popen(['node','e2e-live/workflow.mjs',phase,str(result_path)],
        cwd=ROOT/'frontend',env=env,stdout=log,stderr=log,start_new_session=True)
    try: return process.wait(timeout=360)
    finally:
        if process.poll() is None:
            # Kill only this runner-owned process group, including its Chromium children.
            os.killpg(process.pid,signal.SIGTERM)
            try: process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid,signal.SIGKILL); process.wait(timeout=10)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--allow-create-test-schema', action='store_true')
    parser.add_argument('--output', default='test-results/live-workflow.json')
    args = parser.parse_args()
    report = evidence('live workflow')
    report.update(passed=False, scenario_count=1, stages=[], limitations=['Synthetic catalogue and simulated enterprise orders.',
        'Demo browser identities; configured live model and real Elasticsearch.', 'Two logical model calls, at most six provider HTTP attempts.'])
    stage = 'configuration'
    try:
        require_live()
        if os.name != 'posix': raise ValueError('Run in WSL/Linux for inherited-socket process isolation')
        if not shutil.which('node'): raise ValueError('Node.js must be on PATH')
        if not (ROOT/'frontend/dist/index.html').is_file(): raise ValueError('Build compiled React before running')
        stage = 'retrieval'
        report['retrieval'] = asyncio.run(diagnose())
        if not report['retrieval']['passed']: raise RuntimeError('Live retrieval preflight failed')
        stage = 'postgresql isolation'
        with isolated_postgres(args.allow_create_test_schema) as isolation:
            report['isolation'] = isolation
            report['database_mode'] = isolation['database_mode']
            # No migrations run until the random empty schema has been verified.
            env = dict(os.environ, APP_MODE='demo', ENTERPRISE_URL='',
                       REQUESTER_TOKEN='validation-requester', SECOND_REQUESTER_TOKEN='validation-colleague',
                       APPROVER_TOKEN='validation-approver', ENTERPRISE_TOKEN='validation-enterprise')
            with tempfile.TemporaryDirectory(prefix='procureflow-live-') as folder:
                with open(Path(folder)/'migration.log','wb') as log:
                    subprocess.run([sys.executable,'-m','alembic','upgrade','head'], cwd=ROOT, env=env,
                                   stdout=log, stderr=log, check=True, timeout=60)
                enterprise = Service('app.enterprise:app', env, folder)
                backend = None
                try:
                    stage = 'simulated enterprise HTTP startup'
                    enterprise.start('/catalogue', {'Authorization':'Bearer validation-enterprise'})
                    env = dict(env, ENTERPRISE_URL=enterprise.url)
                    backend = Service('app.main:app', env, folder)
                    stage = 'FastAPI startup'
                    backend.start('/health')
                    child_env = dict(env, PF_LIVE_BASE_URL=backend.url, PF_LIVE_STATE=str(Path(folder)/'state.json'),
                                     PF_LIVE_SCHEMA=isolation['schema'])
                    for phase in ['review','submit','persisted']:
                        stage = 'browser '+phase
                        result_path = Path(folder)/(phase+'.json')
                        with open(Path(folder)/(phase+'.log'),'wb') as log:
                            returncode = browser_phase(phase,result_path,child_env,log)
                        result = json.loads(result_path.read_text()) if result_path.exists() else {'passed':False,'error_type':'BrowserRunnerFailed'}
                        report['stages'].append(dict(stage=stage, **result))
                        if returncode or not result['passed']: raise AssertionError('Browser workflow assertion failed')
                        engine = engine_for(database_url())
                        with engine.connect() as con:
                            tables = set(con.execute(text('SELECT table_name FROM information_schema.tables WHERE table_schema=:s'), {'s':isolation['schema']}).scalars())
                            assert {'requests','audit','checkpoints','checkpoint_writes','checkpoint_blobs'} <= tables
                            assert con.execute(text('SELECT count(*) FROM checkpoints')).scalar() > 0
                            state=json.loads(Path(child_env['PF_LIVE_STATE']).read_text())
                            thread=state['rid']+':'+str(state['req']['version'])
                            count=con.execute(text('SELECT count(*) FROM checkpoints WHERE thread_id=:thread'),{'thread':thread}).scalar()
                            assert count > 0
                            report['stages'].append(dict(stage='PostgreSQL checkpoint for current request version',passed=True,version=state['req']['version'],checkpoint_rows=count))
                        if phase != 'persisted':
                            stage = 'backend process restart'
                            old_pid = backend.process.pid
                            backend.stop(); backend.start('/health')
                            report['stages'].append(dict(stage=stage, passed=True, new_process=backend.process.pid != old_pid))
                    report['passed'] = True
                finally:
                    if backend: backend.close()
                    enterprise.close()
                    engine_for(database_url()).dispose()
    except Exception as exc:
        report['passed'] = False
        report['stages'].append(dict(stage=stage, passed=False, **safe_error(exc)))
    write_report(args.output, report)
    raise SystemExit(0 if report['passed'] else 1)


if __name__ == '__main__': main()
