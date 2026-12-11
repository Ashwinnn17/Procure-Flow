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
from .retrieval_relevance import topic_coverage

# Calibrated on data/retrieval_regression.json with all-MiniLM-L6-v2 and this
# seven-policy corpus. Not an RRF cutoff or a model-independent probability.
MIN_POLICY_COSINE = 0.32


def fuse_candidates(bm25, vector, coverage, limit=4):
    if not coverage['passed']: return []
    eligible={h['_id'] for h in vector if 2*h['_score']-1>=MIN_POLICY_COSINE}
    merged={}
    for hits in (bm25,vector):
        for rank,hit in enumerate(hits,1):
            if hit['_id'] not in eligible: continue
            source={k:v for k,v in hit['_source'].items() if k!='embedding'}
            merged.setdefault(hit['_id'],dict(source=source,score=0))['score']+=1/(60+rank)
    return sorted(merged.values(),key=lambda v:-v['score'])[:limit]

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
        coverage=topic_coverage(query)
        return lexical_retrieve(' '.join(coverage['terms']),limit) if coverage['passed'] else []
    if os.getenv('RETRIEVAL_MODE')!='elasticsearch':
        raise HTTPException(503,'Unknown RETRIEVAL_MODE.')
    index=os.getenv('ELASTICSEARCH_INDEX','procureflow-policies-v1')
    try:
        coverage=topic_coverage(query)
        vector=await asyncio.to_thread(embedding,query)
        async with es_client() as client:
            info=await client.get('/'+index+'/_mapping')
            info.raise_for_status()
            meta=info.json()[index]['mappings'].get('_meta',{})
            if meta.get('embedding_model')!=os.getenv('EMBEDDING_MODEL','sentence-transformers/all-MiniLM-L6-v2'):
                raise ValueError('Embedding model differs from indexed policy model. Reindex using a new index name.')
            if info.json()[index]['mappings'].get('properties',{}).get('embedding',{}).get('similarity')!='cosine':
                raise ValueError('Policy relevance scoring requires a cosine vector mapping.')
            results=await asyncio.gather(
                client.post('/'+index+'/_search',json={'size':10,'query':{'multi_match':{'query':' '.join(coverage['terms']),'fields':['title^2','text','tags']}}}),
                client.post('/'+index+'/_search',json={'size':10,'knn':{'field':'embedding','query_vector':vector,'k':10,'num_candidates':50,'similarity':MIN_POLICY_COSINE}}))
            for response in results: response.raise_for_status()
            if not coverage['passed']: return []
            # A BM25-only hit cannot bypass the semantic floor. Elasticsearch's
            # unboosted cosine kNN score is (1 + cosine)/2; not an RRF confidence.
            return [v['source'] for v in fuse_candidates(results[0].json()['hits']['hits'],results[1].json()['hits']['hits'],coverage,limit)]
    except (httpx.HTTPError,ValueError,KeyError,TypeError,ImportError,OSError) as exc:
        raise HTTPException(503,'Policy retrieval unavailable. Check Elasticsearch, credentials, embedding dependencies and policy indexing. No proposal was submitted.') from exc
