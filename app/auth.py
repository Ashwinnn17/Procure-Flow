import os
import secrets
from fastapi import Header, HTTPException, Request

def demo_mode():
    return os.getenv('APP_MODE','demo') == 'demo'

def users():
    defaults = ['demo-requester','demo-colleague','demo-approver']
    keys = ['REQUESTER_TOKEN','SECOND_REQUESTER_TOKEN','APPROVER_TOKEN']
    tokens = [os.getenv(k) or (d if demo_mode() else '') for k,d in zip(keys,defaults)]
    return [(tokens[0],dict(id='ashwin',name='Ashwin',role='requester',department='Engineering')),
            (tokens[1],dict(id='priya',name='Priya',role='requester',department='Design')),
            (tokens[2],dict(id='manager',name='Procurement manager',role='approver',department='Engineering'))]

def validate_config():
    if os.getenv('LLM_MODE','demo') not in ('demo','gemini','groq'):
        raise RuntimeError('LLM_MODE must be demo, gemini or groq.')
    if os.getenv('APP_MODE','demo') not in ('demo','production'):
        raise RuntimeError('APP_MODE must be demo or production.')
    if not demo_mode():
        tokens = [t for t,_ in users()]+[os.getenv('ENTERPRISE_TOKEN','')]
        if any(len(t)<24 or t.startswith('demo-') for t in tokens) or len(set(tokens))!=4:
            raise RuntimeError('Production requires four distinct secret tokens of at least 24 characters.')

def authenticate(request: Request, authorization: str = Header(default='')):
    if not authorization:
        from .browser import session
        return session(request)['user']
    token = authorization.removeprefix('Bearer ')
    if not authorization.startswith('Bearer '):
        raise HTTPException(401,'Sign in to continue.')
    for secret,user in users():
        if secret and secrets.compare_digest(token,secret):
            return user
    raise HTTPException(401,'Invalid access token.')

def enterprise_auth(authorization: str = Header(default='')):
    secret = os.getenv('ENTERPRISE_TOKEN') or ('demo-enterprise' if demo_mode() else '')
    if not secret or not secrets.compare_digest(authorization,'Bearer '+secret):
        raise HTTPException(401,'Invalid enterprise service token.')

def authorize(req,user):
    if req is None or (req['owner']!=user['id'] and user['role']!='approver'):
        raise HTTPException(404,'Request not found.')
