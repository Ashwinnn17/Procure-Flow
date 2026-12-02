"""Simulated enterprise API. Can run in-process or as a separate HTTP service.
Both services share SQLite in this MVP so approval/stock/budget updates are atomic.
"""
from contextlib import asynccontextmanager
from fastapi import FastAPI, Depends, HTTPException
from .auth import enterprise_auth, validate_config
from .models import VersionInput
from .procurement import quote
from .store import db, init_db, catalogue, get_request, save_request, audit

@asynccontextmanager
async def lifespan(app):
    validate_config()
    init_db()
    yield

app = FastAPI(title='ProcureFlow simulated enterprise API',lifespan=lifespan,dependencies=[Depends(enterprise_auth)])

@app.get('/catalogue')
def products():
    with db() as con: return catalogue(con)

@app.get('/budget/{department}')
def budget(department: str):
    with db() as con:
        row = con.execute('SELECT remaining FROM budgets WHERE department=?',(department,)).fetchone()
        if row is None: raise HTTPException(404,'Unknown department.')
        return dict(department=department,remaining=row['remaining'])

@app.post('/submit/{rid}')
def submit(rid: str, body: VersionInput):
    with db() as con:
        con.execute('BEGIN IMMEDIATE')
        req = get_request(con,rid)
        if not req: raise HTTPException(404,'Request not found.')
        if req['version']!=body.version: raise HTTPException(409,'Request version changed. Reload it.')
        if req['status']=='submitted': return req  # Idempotency by request ID + version.
        if req['status']!='approved' or req['data'].get('approved_version')!=body.version:
            raise HTTPException(409,'This exact request version requires human approval.')
        remaining = con.execute('SELECT remaining FROM budgets WHERE department=?',(req['department'],)).fetchone()['remaining']
        intent = req['data']['intent']
        fresh = quote(intent['items'],intent['budget'],intent['max_days'],catalogue(con),remaining)
        previous = req['data']['quote']
        if not fresh['ready'] or fresh['lines']!=previous['lines'] or fresh['total']!=previous['total']:
            raise HTTPException(409,'Stock, prices or budget changed. Revise the request and obtain new approval.')
        for line in fresh['lines']:
            column = 'internal' if line['source']=='internal' else 'stock'
            con.execute(f'UPDATE products SET {column}={column}-? WHERE id=?',(line['quantity'],line['product_id']))
        con.execute('UPDATE budgets SET remaining=remaining-? WHERE department=?',(fresh['total'],req['department']))
        req['status']='submitted'
        req['data']['submission_reference']=req['id']
        save_request(con,req)
        audit(con,'enterprise',rid,'submitted: budget and stock reserved; no real order placed')
        return req
