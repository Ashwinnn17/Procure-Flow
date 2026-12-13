"""Read-only raw search/score evidence; no LLM calls or database access."""
import argparse
import asyncio
import math
import os
from app.store import ROOT
from app.retrieval import embedding, es_client, retrieve, MIN_POLICY_COSINE, fuse_candidates
from app.retrieval_relevance import topic_coverage
from scripts.validation_common import evidence, safe_error, write_report
import json


async def inspect(cases):
    if os.getenv('RETRIEVAL_MODE')!='elasticsearch': raise ValueError('Elasticsearch required; no local fallback')
    index=os.getenv('ELASTICSEARCH_INDEX','procureflow-policies-v1')
    rows=[]
    async with es_client() as client:
        r=await client.post('/'+index+'/_search',json={'size':100,'query':{'match_all':{}},'_source':['embedding']})
        r.raise_for_status()
        vectors={h['_id']:h['_source']['embedding'] for h in r.json()['hits']['hits']}
        for case in cases:
            vector=await asyncio.to_thread(embedding,case['query'])
            cosine={key:sum(a*b for a,b in zip(vector,values))/(math.sqrt(sum(a*a for a in vector))*math.sqrt(sum(b*b for b in values))) for key,values in vectors.items()}
            results=await asyncio.gather(
                client.post('/'+index+'/_search',json={'size':10,'query':{'multi_match':{'query':case['query'],'fields':['title^2','text','tags']}}}),
                client.post('/'+index+'/_search',json={'size':10,'knn':{'field':'embedding','query_vector':vector,'k':10,'num_candidates':50,'similarity':0.2}}))
            raw={}; rrf={}
            for name,response in zip(['bm25','vector'],results):
                response.raise_for_status()
                raw[name]=[{'id':h['_id'],'score':h['_score'],'cosine':cosine[h['_id']]} for h in response.json()['hits']['hits']]
                for rank,hit in enumerate(raw[name],1): rrf[hit['id']]=rrf.get(hit['id'],0)+1/(60+rank)
            actual=[p['id'] for p in await retrieve(case['query'])]
            coverage=topic_coverage(case['query'])
            filtered=await asyncio.gather(
                client.post('/'+index+'/_search',json={'size':10,'query':{'multi_match':{'query':' '.join(coverage['terms']),'fields':['title^2','text','tags']}}}),
                client.post('/'+index+'/_search',json={'size':10,'knn':{'field':'embedding','query_vector':vector,'k':10,'num_candidates':50,'similarity':MIN_POLICY_COSINE}}))
            for response in filtered: response.raise_for_status()
            fused=fuse_candidates(filtered[0].json()['hits']['hits'],filtered[1].json()['hits']['hits'],coverage)
            trace={name:[{'id':h['_id'],'score':h['_score'],'cosine':cosine[h['_id']]} for h in response.json()['hits']['hits']] for name,response in zip(['bm25','vector'],filtered)}
            if case['id']=='no-answer-original':
                explanation=await client.post('/'+index+'/_explain/POL-004',json={'query':{'multi_match':{'query':case['query'],'fields':['title^2','text','tags']}}})
                explanation.raise_for_status()
                trace['original_bm25_explanation']=explanation.json().get('explanation')
            rows.append(dict(**case,candidates=raw,cosines=cosine,coverage=coverage,cosine_floor=MIN_POLICY_COSINE,
                             gated_search=trace,gated_rrf=[{'id':v['source']['id'],'score':v['score']} for v in fused],
                             ungated_rrf=sorted([{'id':key,'score':score} for key,score in rrf.items()],key=lambda r:-r['score']),actual=actual,
                             passed=case['expected'] in actual if case['expected'] else not actual))
    return rows


async def inspect_planning():
    """Trace ranked per-query hits, deduplication and the actual final cap."""
    from app import workflow
    rows=[]
    original=workflow.retrieve
    try:
        for category in ['keyboard','mouse','monitor','dock','mixed']:
            queries=[]
            async def traced(query,limit=4):
                hits=await retrieve(query,limit)
                queries.append(dict(query=query,limit=limit,ids=[p['id'] for p in hits]))
                return hits
            workflow.retrieve=traced
            items=[{'role':'general','category':category}]
            expected=['POL-006']
            if category=='mixed':
                items=[{'role':'developer','category':'laptop'},{'role':'general','category':'keyboard'}]
                expected.append('POL-002')
            result=await workflow.policy_node({'intent':{'items':items}})
            ids=[p['id'] for p in result['citations']]
            rows.append(dict(category=category,queries=queries,expected=expected,actual=ids,
                             passed=all(p in ids for p in expected) and len(ids)<=4 and len(ids)==len(set(ids))))
    finally:
        workflow.retrieve=original
    return rows


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',default='test-results/relevance.json')
    parser.add_argument('--cases',default='data/retrieval_regression.json')
    parser.add_argument('--planning',action='store_true',help='Also verify peripheral and mixed-request final citations')
    args=parser.parse_args()
    report=evidence('Elasticsearch relevance regression/calibration')
    report['limitations']=['Regression/calibration queries; not held-out evidence.','Raw searches reproduce the original ungated candidate queries.','Query text here is explicit fixture input; live interpreter rewrites are recorded separately by evaluate_suite.']
    try:
        cases=json.loads((ROOT/args.cases).read_text())
        report['results']=asyncio.run(inspect(cases))
        report['scenarios']={'passed':sum(r['passed'] for r in report['results']),'total':len(cases)}
        report['passed']=all(r['passed'] for r in report['results'])
        if args.planning:
            report['planning']=asyncio.run(inspect_planning())
            report['passed']=report['passed'] and all(r['passed'] for r in report['planning'])
    except Exception as exc: report.update(passed=False,**safe_error(exc))
    write_report(args.output,report)
    raise SystemExit(0 if report['passed'] else 1)


if __name__=='__main__': main()
