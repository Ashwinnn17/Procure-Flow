import asyncio
import os
import httpx
from fastapi import HTTPException
from .enterprise import app as enterprise_app

async def call_tool(method,path,payload=None):
    url = os.getenv('ENTERPRISE_URL')
    transport = None if url else httpx.ASGITransport(app=enterprise_app)
    token = os.getenv('ENTERPRISE_TOKEN') or 'demo-enterprise'
    async with httpx.AsyncClient(base_url=url or 'http://enterprise',transport=transport,timeout=8,trust_env=False,
                                 headers={'Authorization':'Bearer '+token}) as client:
        for attempt in range(3):
            try:
                r = await client.request(method,path,json=payload)
                if r.status_code>=500:
                    r.raise_for_status()
                if r.status_code>=400:
                    raise HTTPException(r.status_code,r.json().get('detail','Enterprise request failed.'))
                return r.json()
            except (httpx.TransportError,httpx.HTTPStatusError) as exc:
                if attempt==2:
                    raise HTTPException(503,'Enterprise service is unavailable. No success is assumed; retry to reconcile the request safely.') from exc
                await asyncio.sleep(0.15*(2**attempt))
