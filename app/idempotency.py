"""Durable creation identity; only short transactions, never locks across I/O.

Concurrent retries may repeat planning, but response + proposal + audit commit
atomically once. An unfinished reservation is retryable after any process crash.
"""
import hashlib
import json
from fastapi import HTTPException
from .store import db, now


def reserve(user, operation, key, payload):
    if key is None: return None  # Backwards-compatible unkeyed API clients.
    if not key.strip(): raise HTTPException(422,'Idempotency-Key must not be blank.')
    token=(user['id'],operation,key)
    digest=hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
    with db() as con:
        con.execute('BEGIN IMMEDIATE')
        con.execute('INSERT OR IGNORE INTO creation_operations(owner,operation,idem_key,payload_hash,created) VALUES (?,?,?,?,?)',(*token,digest,now()))
        row=con.execute('SELECT payload_hash FROM creation_operations WHERE owner=? AND operation=? AND idem_key=?',token).fetchone()
        if row['payload_hash']!=digest:
            raise HTTPException(409,'Idempotency-Key was already used with a different payload. Retry the original operation or use a new key for a new request.')
    return token


def replay(con, token):
    if token is None: return None
    row=con.execute('SELECT response FROM creation_operations WHERE owner=? AND operation=? AND idem_key=?',token).fetchone()
    return json.loads(row['response']) if row and row['response'] is not None else None


def complete(con, token, response):
    if token is not None:
        con.execute('UPDATE creation_operations SET response=? WHERE owner=? AND operation=? AND idem_key=?',(json.dumps(response),*token))


def cached(token):
    if token is None: return None
    with db() as con: return replay(con,token)


def finish(token, response):
    if token is None: return response
    with db() as con:
        con.execute('BEGIN IMMEDIATE')
        previous=replay(con,token)
        if previous is not None: return previous
        complete(con,token,response)
    return response
