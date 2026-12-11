"""Check required connections without modifying enterprise records.

For strict HTTPS, policy-content, encoder inference, BM25/kNN and planning
retrieval checks, run python -m scripts.check_retrieval (no local fallback).
"""
import asyncio
import os
from app.store import db
from app.retrieval import es_client

def main():
    errors=0
    try:
        with db() as con:
            con.execute('SELECT 1')
            con.execute('SELECT COUNT(*) FROM requests')
        print('PASS: application database and migration')
    except Exception as exc:
        print('FAIL: database unavailable or migrations missing ('+type(exc).__name__+'). Run alembic upgrade head.');errors+=1
    if os.getenv('RETRIEVAL_MODE','local')=='elasticsearch':
        async def check():
            async with es_client() as client:
                response=await client.get('/');response.raise_for_status()
                print('PASS: Elasticsearch '+response.json().get('version',{}).get('number','unknown'))
                index=os.getenv('ELASTICSEARCH_INDEX','procureflow-policies-v1')
                response=await client.get('/'+index+'/_count')
                if response.status_code==404:
                    print('FAIL: policy index missing. Restore from data/policies.json using python -m scripts.index_policies; no PostgreSQL request reindex is needed.')
                response.raise_for_status()
                count=response.json()['count']
                if not count: raise ValueError('Empty policy index')
                print(f'PASS: {count} indexed policy passages')
                response=await client.get('/'+index+'/_mapping');response.raise_for_status()
                mapping=response.json()[index]['mappings']
                model=os.getenv('EMBEDDING_MODEL','sentence-transformers/all-MiniLM-L6-v2')
                if mapping.get('_meta',{}).get('embedding_model')!=model:
                    raise ValueError('Policy embedding model mismatch')
                vector=mapping.get('properties',{}).get('embedding',{})
                if vector.get('type')!='dense_vector' or vector.get('similarity')!='cosine':
                    raise ValueError('Policy vector mapping mismatch')
                print(f"PASS: policy model metadata and cosine vectors ({vector.get('dims')} dimensions)")
        try: asyncio.run(check())
        except Exception as exc:
            import httpx
            status=f' HTTP {exc.response.status_code}' if isinstance(exc,httpx.HTTPStatusError) else ''
            print('FAIL: Elasticsearch or policy index ('+type(exc).__name__+status+').');errors+=1
    else: print('INFO: local lexical retrieval; Elasticsearch not required')
    mode=os.getenv('LLM_MODE','demo')
    if mode=='demo': print('INFO: offline demo parser; no LLM key required')
    else:
        key=os.getenv('GEMINI_API_KEY' if mode=='gemini' else 'GROQ_API_KEY')
        if key and os.getenv('LLM_MODEL'): print('PASS: LLM configuration present (live API call not made)')
        else: print('FAIL: missing model ID or provider key');errors+=1
    raise SystemExit(1 if errors else 0)

if __name__=='__main__': main()
