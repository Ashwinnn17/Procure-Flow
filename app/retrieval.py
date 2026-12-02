"""Local lexical demo retrieval or Elasticsearch BM25 + dense-vector RRF.
Fusion runs in Python, avoiding a dependency on licensed ES RRF retrievers.
"""
import asyncio
import os
from pathlib import Path
from functools import lru_cache
import httpx
from fastapi import HTTPException
from .procurement import retrieve as lexical_retrieve

@lru_cache(maxsize=1)
def encoder():
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer(os.getenv('EMBEDDING_MODEL','sentence-transformers/all-MiniLM-L6-v2'),device='cpu')

def embedding(text):
    return encoder().encode(text,normalize_embeddings=True).tolist()

def es_client():
    headers={}
    auth=None
    if os.getenv('ELASTICSEARCH_API_KEY'):
        headers['Authorization']='ApiKey '+os.environ['ELASTICSEARCH_API_KEY']
    elif os.getenv('ELASTICSEARCH_USERNAME'):
        auth=(os.environ['ELASTICSEARCH_USERNAME'],os.getenv('ELASTICSEARCH_PASSWORD',''))
    import ssl
    ca=os.getenv('ELASTICSEARCH_CA_CERT')
    verify=ssl.create_default_context(cafile=str(Path(ca).expanduser())) if ca else True
    return httpx.AsyncClient(base_url=os.getenv('ELASTICSEARCH_URL','http://localhost:9200'),headers=headers,auth=auth,verify=verify,timeout=20)

async def retrieve(query,limit=4):
    if os.getenv('RETRIEVAL_MODE','local')=='local':
        return lexical_retrieve(query,limit)
    if os.getenv('RETRIEVAL_MODE')!='elasticsearch':
        raise HTTPException(503,'Unknown RETRIEVAL_MODE.')
    index=os.getenv('ELASTICSEARCH_INDEX','procureflow-policies-v1')
    try:
        vector=await asyncio.to_thread(embedding,query)
        async with es_client() as client:
            info=await client.get('/'+index+'/_mapping')
            info.raise_for_status()
            meta=info.json()[index]['mappings'].get('_meta',{})
            if meta.get('embedding_model')!=os.getenv('EMBEDDING_MODEL','sentence-transformers/all-MiniLM-L6-v2'):
                raise ValueError('Embedding model differs from indexed policy model. Reindex using a new index name.')
            results=await asyncio.gather(
                client.post('/'+index+'/_search',json={'size':10,'query':{'multi_match':{'query':query,'fields':['title^2','text','tags']}}}),
                client.post('/'+index+'/_search',json={'size':10,'knn':{'field':'embedding','query_vector':vector,'k':10,'num_candidates':50,'similarity':0.2}}))
            merged={}
            for response in results:
                response.raise_for_status()
                for rank,hit in enumerate(response.json()['hits']['hits'],1):
                    ident=hit['_id']
                    source={k:v for k,v in hit['_source'].items() if k!='embedding'}
                    merged.setdefault(ident,dict(source=source,score=0))['score']+=1/(60+rank)
            return [v['source'] for v in sorted(merged.values(),key=lambda v:-v['score'])[:limit]]
    except (httpx.HTTPError,ValueError,KeyError,ImportError,OSError) as exc:
        raise HTTPException(503,'Policy retrieval unavailable. Check Elasticsearch, credentials, embedding dependencies and policy indexing. No proposal was submitted.') from exc
