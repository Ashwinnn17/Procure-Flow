import logging
import json
import os
import time
import uuid
from contextlib import asynccontextmanager
from fastapi import FastAPI, Depends, HTTPException, Request, Header
from typing import Annotated
from fastapi.responses import RedirectResponse, FileResponse
from fastapi.staticfiles import StaticFiles

from pydantic import ValidationError
from .auth import authenticate, authorize, demo_mode, users, validate_config
from .models import ChatInput, Decision, StructuredRequest, VersionInput, Intent
from .interpreter import interpret
from .requirements import validate_requirements
from .procurement import quote, normalize
from .retrieval import retrieve
from .store import ROOT, POLICIES, db, init_db, get_request, save_request, audit, decode
from .tools import call_tool
from . import idempotency

CreationKey = Annotated[str | None, Header(alias='Idempotency-Key',min_length=1,max_length=128)]

@asynccontextmanager
async def lifespan(app):
    validate_config()
    init_db()
    from .workflow import checkpoint_context, approval_graph
    async with checkpoint_context() as saver:
        app.state.approval_graph=approval_graph(saver)
        yield

app = FastAPI(title='ProcureFlow',version='0.1.0',lifespan=lifespan)
from .browser import router as browser_router
app.include_router(browser_router)
FRONTEND = ROOT / 'frontend' / 'dist'
if (FRONTEND / 'assets').is_dir():
    app.mount('/assets', StaticFiles(directory=FRONTEND / 'assets'), name='frontend-assets')


@app.middleware('http')
async def security_headers(request: Request,call_next):
    started=time.perf_counter()
    response = await call_next(request)
    logging.getLogger("procureflow").info("%s %s status=%d duration_ms=%d",request.method,request.url.path,response.status_code,round((time.perf_counter()-started)*1000))
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['X-Frame-Options']='DENY'
    response.headers['Referrer-Policy']='same-origin'
    if request.url.path=='/':
        response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; frame-ancestors 'none'"
    if request.url.path.startswith('/api'):
        response.headers['Cache-Control']='no-store'
    return response

@app.get('/')
def home():
    return FileResponse(FRONTEND / 'index.html') if (FRONTEND / 'index.html').is_file() else RedirectResponse('/docs')

@app.get('/health')
def health():
    with db() as con: con.execute('SELECT 1')
    return {'status':'ok','version':'0.1.0'}

@app.get('/api/config')
def config():
    return dict(demo=demo_mode(),llm_mode=os.getenv('LLM_MODE','demo'),
                accounts=[u for _,u in users()] if demo_mode() else [])

@app.get('/api/me')
def me(user=Depends(authenticate)): return user

@app.get('/api/catalogue')
async def catalogue(user=Depends(authenticate)): return await call_tool('GET','/catalogue')

@app.get('/api/policies')
def policies(user=Depends(authenticate)): return POLICIES

@app.get('/api/budget')
async def budget(user=Depends(authenticate)): return await call_tool('GET','/budget/'+user['department'])

@app.get('/api/requests')
def requests(user=Depends(authenticate)):
    with db() as con:
        rows=con.execute('SELECT * FROM requests ORDER BY updated DESC') if user['role']=='approver' else con.execute('SELECT * FROM requests WHERE owner=? ORDER BY updated DESC',(user['id'],))
        return [decode(r) for r in rows]

@app.get('/api/requests/{rid}')
def request_detail(rid: str,user=Depends(authenticate)):
    with db() as con:
        req=get_request(con,rid)
        authorize(req,user)
        return req

@app.get('/api/activity')
def activity(user=Depends(authenticate)):
    with db() as con:
        if user['role']=='approver':
            return [dict(r) for r in con.execute('SELECT * FROM audit ORDER BY id DESC LIMIT 100')]
        return [dict(r) for r in con.execute('SELECT a.* FROM audit a JOIN requests r ON a.request_id=r.id WHERE r.owner=? ORDER BY a.id DESC LIMIT 100',(user['id'],))]

@app.get('/api/metrics')
def metrics(user=Depends(authenticate)):
    with db() as con:
        clause='' if user['role']=='approver' else ' WHERE owner=?'
        args=() if user['role']=='approver' else (user['id'],)
        row=con.execute('SELECT COUNT(*) AS runs, COALESCE(SUM(success),0) AS successes, COALESCE(AVG(duration_ms),0) AS average_ms FROM runs'+clause,args).fetchone()
        return dict(row)

def load_owned(rid,user,version=None):
    with db() as con: req=get_request(con,rid)
    authorize(req,user)
    if req['owner']!=user['id']: raise HTTPException(403,'Only the requester can revise this proposal.')
    if version is None or version!=req['version']: raise HTTPException(409,'Reload the latest request version before revising.')
    return req

async def build_request(intent,user,message,current=None,creation=None,decorate=None):
    if user['role']!='requester': raise HTTPException(403,'Use a requester account to create or revise proposals.')
    if current and current['status']=='submitted': raise HTTPException(409,'Submitted requests are immutable. Start a new request.')
    try: items=normalize([i.model_dump() for i in intent.items])
    except ValueError as exc: raise HTTPException(422,str(exc)) from exc
    intent_data=dict(items=items,budget=intent.budget,max_days=intent.max_days)
    from .workflow import planning_graph
    planned=await planning_graph.ainvoke({'intent':intent_data,'department':user['department']})
    proposal=planned['quote']
    trace=[dict(step='Interpret request',detail='Requirements validated against the request schema.'),
           dict(step='Retrieve policy',detail='Supplier, role, reuse, budget, approval and delivery policies loaded.'),
           dict(step='Check enterprise data',detail='Catalogue, available inventory and department budget queried.'),
           dict(step='Build proposal',detail='Reuse eligible stock first, then allocate cheapest eligible supplier stock.'),
           dict(step='Validate',detail='Product IDs, specifications, prices, totals, stock and limits checked in code.'),
           dict(step='Await human review' if proposal['ready'] else 'Resolve blockers',detail='Nothing has been submitted.')]
    history=(current['data'].get('history',[]) if current else [])+[dict(role='user',text=message)]
    summary=f"Proposal estimated at INR {proposal['total']:,}. " + ('Ready for independent approval.' if proposal['ready'] else ' '.join(proposal['blockers']))
    history.append(dict(role='assistant',text=summary))
    req=dict(id=current['id'] if current else 'PR-'+uuid.uuid4().hex[:8].upper(),owner=user['id'],department=user['department'],
             version=current['version']+1 if current else 1,status='pending_approval' if proposal['ready'] else 'needs_information',
             data=dict(intent=intent_data,quote=proposal,trace=trace,history=history[-60:]))
    with db() as con:
        con.execute('BEGIN IMMEDIATE')
        previous=idempotency.replay(con,creation)
        if previous is not None: return previous
        if current:
            latest=get_request(con,current['id'])
            if latest['version']!=current['version'] or latest['status']!=current['status']:
                raise HTTPException(409,'Request changed while planning. Reload and retry.')
        save_request(con,req)
        audit(con,user['id'],req['id'],'proposal created' if not current else 'proposal revised; prior approval invalidated')
        result=dict(kind='proposal',message=summary,request=req)
        if decorate: result=decorate(result)
        idempotency.complete(con,creation,result)
    if proposal['ready']:
        await app.state.approval_graph.ainvoke({'request_id':req['id'],'version':req['version']}, {'configurable':{'thread_id':req['id']+':'+str(req['version'])}})
    return result

@app.post('/api/requests')
async def structured(body: StructuredRequest,user=Depends(authenticate),idempotency_key: CreationKey=None):
    if user['role']!='requester': raise HTTPException(403,'Use a requester account to create proposals.')
    token=idempotency.reserve(user,'structured-create',idempotency_key,body.model_dump())
    previous=idempotency.cached(token)
    if previous is not None: return previous
    return await build_request(Intent(action='purchase',**body.model_dump()),user,'Created from structured request form.',creation=token)

@app.put('/api/requests/{rid}')
async def revise_structured(rid: str,body: StructuredRequest,version: int,user=Depends(authenticate)):
    current=load_owned(rid,user,version)
    return await build_request(Intent(action='purchase',**body.model_dump()),user,'Revised from structured request form.',current)

@app.post('/api/chat')
async def chat(body: ChatInput,user=Depends(authenticate),idempotency_key: CreationKey=None):
    started=time.perf_counter()
    success=False
    action='interpret'
    token=idempotency.reserve(user,'chat-create',idempotency_key,body.model_dump()) if not body.request_id else None
    previous=idempotency.cached(token)
    if previous is not None: return previous
    try:
        current=load_owned(body.request_id,user,body.expected_version) if body.request_id else None
        try:
            intent,mode=await interpret(body.message,current['data']['intent'] if current else None,body.clarification_context)
            # Validate again at the persistence boundary, independent of provider output.
            intent=validate_requirements(intent,body.message,current['data']['intent'] if current else None,body.clarification_context)
        except (ValueError,ValidationError) as exc: raise HTTPException(422,'Invalid quantity or budget. Quantities must be 1–100 and budgets non-negative.') from exc
        except RuntimeError as exc: raise HTTPException(503,str(exc)) from exc
        action=intent.action
        def decorate(result):
            return dict(**result,mode=mode,elapsed_ms=round((time.perf_counter()-started)*1000))
        if action=='clarify': result=dict(kind='clarification',message=intent.question)
        elif action=='policy':
            citations=await retrieve(intent.question or body.message)
            result=dict(kind='policy',message='Relevant company policy passages are shown below.' if citations else 'No matching policy was found. Please clarify the topic; no rule will be invented.',citations=citations)
        elif action in ('stock','compare'):
            products=await call_tool('GET','/catalogue')
            q=(intent.question or body.message).lower()
            cats=[c for c in ['laptop','monitor','keyboard','mouse','dock'] if c in q or (c=='mouse' and 'mice' in q)]
            products=[p for p in products if not cats or p['category'] in cats]
            result=dict(kind=action,message='Current simulated inventory.' if action=='stock' else 'Catalogue comparison. Prices include simulated taxes and delivery; supplier eligibility is shown.',products=products,citations=await retrieve('stock inventory' if action=='stock' else 'supplier standards price'))
        elif action=='status':
            rid=intent.reference or body.request_id
            if not rid: result=dict(kind='clarification',message='Provide a request reference, such as PR-1234ABCD, or open an existing request.')
            else:
                req=request_detail(rid,user)
                result=dict(kind='status',message=f"{rid}: {req['status'].replace('_',' ')} (version {req['version']}).",request=req)
        else:
            result=await build_request(intent,user,body.message,current,creation=token,decorate=decorate)
            success=True
            return result
        success=True
        return idempotency.finish(token,decorate(result))
    finally:
        with db() as con:
            con.execute('INSERT INTO runs(owner,action,duration_ms,success) VALUES (?,?,?,?)',(user['id'],action,round((time.perf_counter()-started)*1000),int(success)))

@app.post('/api/requests/{rid}/decision')
async def decision(rid: str,body: Decision,user=Depends(authenticate)):
    if user['role']!='approver': raise HTTPException(403,'An independent approver is required.')
    req=request_detail(rid,user)
    if req['version']!=body.version: raise HTTPException(409,'Request version changed. Reload it.')
    from langgraph.types import Command
    config={'configurable':{'thread_id':rid+':'+str(body.version)}}
    graph=app.state.approval_graph
    # Recreate a missing interrupt after a crash between the DB commit and checkpoint.
    snapshot=await graph.aget_state(config)
    if not snapshot.values:
        await graph.ainvoke({'request_id':rid,'version':body.version},config)
    if req['status'] not in ('pending_approval','approved','rejected'):
        raise HTTPException(409,'This request is not awaiting review.')
    if req['status'] in ('approved','rejected'):
        desired='approved' if body.decision=='approve' else 'rejected'
        if req['status']!=desired: raise HTTPException(409,'This version has already been reviewed.')
    await graph.ainvoke(Command(resume={'actor':user['id'],'decision':body.decision}),config)
    return request_detail(rid,user)

@app.post('/api/requests/{rid}/undo-decision')
def undo_decision(rid: str,body: VersionInput,user=Depends(authenticate)):
    if user['role']!='approver':
        raise HTTPException(403,'Only the approver who made the decision can undo it.')
    with db() as con:
        # Serialize against submission and revision; re-read inside the transaction.
        con.execute('BEGIN IMMEDIATE')
        req=get_request(con,rid)
        authorize(req,user)
        if req['version']!=body.version:
            raise HTTPException(409,'Request version changed. Reload it.')
        if req['status'] not in ('approved','rejected'):
            raise HTTPException(409,'Only an approval or rejection before submission can be undone.')
        if req['owner']==user['id'] or req['data'].get('reviewed_by')!=user['id']:
            raise HTTPException(403,'Only the independent approver who made the decision can undo it.')
        previous=req['status']
        req['version']+=1
        req['status']='pending_approval'
        req['data'].pop('approved_version',None)
        req['data'].pop('reviewed_by',None)
        detail=f'{user["name"]} undid the {"approval" if previous=="approved" else "rejection"} of version {body.version}. Version {req["version"]} awaits independent review; proposal items and totals are unchanged.'
        req['data'].setdefault('trace',[]).append(dict(step='Decision undone',detail=detail))
        req['data']['history']=(req['data'].get('history',[])+[dict(role='assistant',text=detail)])[-60:]
        save_request(con,req)
        audit(con,user['id'],rid,detail)
    # A new version uses a fresh LangGraph thread. The decision endpoint creates
    # its interrupt on demand, including after a process restart.
    return req

@app.post('/api/requests/{rid}/submit')
async def submit(rid: str,body: VersionInput,user=Depends(authenticate)):
    request_detail(rid,user)  # Ownership/role checked before invoking the service.
    return await call_tool('POST','/submit/'+rid,body.model_dump())
