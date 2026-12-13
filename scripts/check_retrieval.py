"""Read-only, fail-closed HTTPS/encoder/BM25/kNN/fusion diagnostic."""
import argparse
import asyncio
import math
import os
from pathlib import Path
import httpx
from app.store import POLICIES
from app.retrieval import es_client, embedding, retrieve
from scripts.validation_common import evidence, write_report, safe_error


async def diagnose():
    report = evidence('retrieval')
    report['scenario_count'] = 7
    report['stages'] = []
    stage = 'configuration'
    try:
        if os.getenv('RETRIEVAL_MODE') != 'elasticsearch':
            raise ValueError('RETRIEVAL_MODE must be elasticsearch')
        if not os.getenv('ELASTICSEARCH_URL', '').startswith('https://'):
            raise ValueError('Authenticated HTTPS is required')
        if not (os.getenv('ELASTICSEARCH_API_KEY') or
                (os.getenv('ELASTICSEARCH_USERNAME') and os.getenv('ELASTICSEARCH_PASSWORD'))):
            raise ValueError('Elasticsearch authentication is missing')
        ca = os.getenv('ELASTICSEARCH_CA_CERT')
        if ca and not Path(ca).expanduser().is_file():
            raise ValueError('Configured CA file does not exist in this environment')
        index = os.getenv('ELASTICSEARCH_INDEX', 'procureflow-policies-v1')
        model = os.getenv('EMBEDDING_MODEL', 'sentence-transformers/all-MiniLM-L6-v2')
        report.update(index=index, embedding_model=model, tls_verification=True,
                      ca='configured file' if ca else 'system trust store')
        async with es_client() as client:
            stage = 'connectivity'
            r = await client.get('/'); r.raise_for_status()
            report['stages'].append(dict(stage=stage, passed=True, version=r.json()['version']['number']))
            stage = 'indexing'
            r = await client.get('/'+index+'/_mapping'); r.raise_for_status()
            mapping = r.json()[index]['mappings']
            r = await client.post('/'+index+'/_search', json={'size':100, 'query':{'match_all':{}}, '_source':['id','title','text','tags']})
            r.raise_for_status()
            hits = r.json()['hits']['hits']
            expected = {p['id']:p for p in POLICIES}
            actual = {h['_id']:h['_source'] for h in hits}
            r = await client.get('/'+index+'/_count'); r.raise_for_status()
            if actual != expected or r.json()['count'] != len(expected):
                raise ValueError('Index IDs/content differ from the seven source policies; use a separate validation index')
            report['stages'].append(dict(stage=stage, passed=True, ids=sorted(actual), count=len(actual)))
            stage = 'embedding'
            vector = await asyncio.to_thread(embedding, 'approved supplier policy')
            if not vector or not all(math.isfinite(x) for x in vector) or not 0.99 < sum(x*x for x in vector) < 1.01:
                raise ValueError('Encoder did not return a finite normalized vector')
            spec = mapping.get('properties', {}).get('embedding', {})
            if (mapping.get('_meta', {}).get('embedding_model') != model or
                    spec.get('dims') != len(vector) or spec.get('type') != 'dense_vector' or
                    spec.get('similarity') != 'cosine' or spec.get('index') is not True):
                raise ValueError('Encoder metadata/dimensions/mapping mismatch; use a separate validation index')
            report['stages'].append(dict(stage=stage, passed=True, dimensions=len(vector)))
            for stage, query in [('bm25', {'query':{'multi_match':{'query':'approved supplier policy','fields':['title^2','text','tags']}}}),
                                 ('vector', {'knn':{'field':'embedding','query_vector':vector,'k':4,'num_candidates':50,'similarity':0.2}})]:
                r = await client.post('/'+index+'/_search', json={'size':4, **query}); r.raise_for_status()
                ids = [h['_id'] for h in r.json()['hits']['hits']]
                if 'POL-001' not in ids:
                    raise ValueError('Expected supplier policy absent from top four results')
                report['stages'].append(dict(stage=stage, passed=True, ids=ids))
        stage = 'fusion'
        queries = [('approved suppliers','POL-001'), ('developer laptop RAM standards','POL-002'),
                   ('reuse internal inventory','POL-003'), ('budget overspend','POL-004'),
                   ('independent approval revisions','POL-005'), ('onboarding bundle','POL-006'),
                   ('delivery calendar days','POL-007')]
        results = []
        for query, expected_id in queries:
            ids = [p['id'] for p in await retrieve(query, 4)]
            results.append(dict(query=query, expected=expected_id, actual=ids, passed=expected_id in ids))
        report['stages'].append(dict(stage=stage, passed=all(r['passed'] for r in results), results=results))
        stage = 'planning'
        from app.workflow import policy_node
        planned = await policy_node({'intent':{'items':[{'role':'developer','category':'laptop','quantity':5}]}})
        ids = [p['id'] for p in planned['citations']]
        report['stages'].append(dict(stage=stage,passed='POL-002' in ids,expected='POL-002',actual=ids))
        report['passed'] = all(s['passed'] for s in report['stages'])
    except Exception as exc:
        guidance = {
            'configuration':'Require elasticsearch mode, HTTPS, credentials and an existing CA file; no fallback is allowed.',
            'connectivity':'Check WSL Elasticsearch availability, HTTPS certificate trust and authentication.',
            'indexing':'For HTTP 404, run scripts.index_policies. For mismatched content, create a separate validation index; do not overwrite the existing index.',
            'embedding':'Check encoder installation/cache and compare model metadata, dimensions and cosine/index mapping; use a separate index for mismatches.',
            'bm25':'Inspect BM25 response/status and supplier passage relevance.',
            'vector':'Inspect kNN response/status, vector mapping and supplier passage relevance.',
            'fusion':'Inspect the per-query expected/actual top-four IDs.',
            'planning':'Check that equipment-specific standards survive planning retrieval alongside governance passages.'}
        report['stages'].append(dict(stage=stage, passed=False, next_step=guidance[stage], **safe_error(exc)))
        report['passed'] = False
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', default='test-results/retrieval.json')
    args = parser.parse_args()
    report = asyncio.run(diagnose())
    write_report(args.output, report)
    raise SystemExit(0 if report['passed'] else 1)


if __name__ == '__main__': main()
