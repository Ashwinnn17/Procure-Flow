"""Single-process, opaque browser sessions. API bearer clients remain independent.

Production browser login is deliberately unavailable until an identity provider
is integrated. Demo identity selection never works in production.
"""
import secrets
import time
from threading import Lock
from urllib.parse import urlsplit
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field
from .auth import demo_mode, users

router = APIRouter(prefix='/api/session')
COOKIE = 'procureflow_session'
TTL = 3600
_sessions = {}
_lock = Lock()

def check_origin(request):
    origin = request.headers.get('origin', '')
    # Compare the original browser host, preserved by the Vite proxy.
    expected = str(request.base_url).rstrip('/')
    if origin != expected or urlsplit(origin).scheme not in ('http', 'https'):
        raise HTTPException(403, 'Browser origin rejected.')

def session(request):
    sid = request.cookies.get(COOKIE, '')
    with _lock:
        now = time.monotonic()
        for key in list(_sessions):
            if _sessions[key]['expires'] <= now:
                del _sessions[key]
        value = _sessions.get(sid)
    if not value or value['demo'] != demo_mode():
        raise HTTPException(401, 'Session expired. Sign in again.')
    if request.method not in ('GET', 'HEAD', 'OPTIONS'):
        check_origin(request)
        if not secrets.compare_digest(request.headers.get('x-csrf-token', ''), value['csrf']):
            raise HTTPException(403, 'CSRF validation failed. Reload and sign in again.')
    return value

class Login(BaseModel):
    account_id: str = Field(max_length=100)

@router.post('')
def login(body: Login, request: Request, response: Response):
    check_origin(request)
    if not demo_mode():
        raise HTTPException(403, 'Demo sign-in is disabled in production. Use an authenticated API client.')
    user = next((u for _, u in users() if u['id'] == body.account_id), None)
    if not user:
        raise HTTPException(401, 'Unknown demo account.')
    sid, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    with _lock:
        now = time.monotonic()
        for key in list(_sessions):
            if _sessions[key]['expires'] <= now:
                del _sessions[key]
        _sessions.pop(request.cookies.get(COOKIE, ''), None)
        if len(_sessions) >= 1000:
            raise HTTPException(503, 'Session capacity reached. Try later.')
        _sessions[sid] = dict(user=user, csrf=csrf, expires=now + TTL, demo=True)
    response.set_cookie(COOKIE, sid, max_age=TTL, httponly=True,
                        secure=not demo_mode() or request.url.scheme == 'https', samesite='strict', path='/api')
    return dict(user=user, csrf=csrf)

@router.get('')
def current(request: Request):
    value = session(request)
    return dict(user=value['user'], csrf=value['csrf'])

@router.delete('')
def logout(request: Request, response: Response):
    session(request)
    with _lock:
        _sessions.pop(request.cookies.get(COOKIE, ''), None)
    response.delete_cookie(COOKIE, path='/api', httponly=True, samesite='strict')
    return {'signed_out': True}
