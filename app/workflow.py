"""Bounded LangGraph planning and durable, version-bound approval interrupts."""
import os
import asyncio
from contextlib import asynccontextmanager
from typing import TypedDict
from fastapi import HTTPException
from langgraph.graph import StateGraph, START, END
from langgraph.types import interrupt
from .store import ROOT, database_url, db, get_request, save_request, audit
from .tools import call_tool
from .procurement import quote
from .retrieval import retrieve

class Plan(TypedDict, total=False):
    intent: dict
    department: str
    citations: list
    products: list
    funds: dict
    quote: dict

async def policy_node(state):
    # Role standards apply to laptops. Peripheral requests instead need equipment
    # scope evidence; role words otherwise bias their query towards laptop rules.
    # Keep the two facets separate for mixed requests so neither is diluted.
    items=state['intent']['items']
    laptops=sorted({i['role']+' laptop' for i in items if i['category']=='laptop'})
    peripherals=sorted({i['category'] for i in items if i['category']!='laptop'})
    queries=[]
    if laptops: queries.append(' '.join(laptops)+' role standards')
    if peripherals: queries.append(' '.join(peripherals)+' equipment scope')
    results=await asyncio.gather(*(retrieve(query,2) for query in queries),
                                retrieve('supplier budget approval inventory delivery',4))
    # Round-robin the equipment facets before governance, then deduplicate and
    # apply the citation cap. Evidence still consists only of retrieved passages.
    specific=[]
    for rank in range(max(map(len,results[:-1]),default=0)):
        specific.extend(hits[rank] for hits in results[:-1] if rank<len(hits))
    governance=results[-1]
    passages={}
    for passage in specific+governance:
        passages.setdefault(passage['id'],passage)
    return {'citations':list(passages.values())[:4]}

async def tools_node(state):
    return {'products':await call_tool('GET','/catalogue'), 'funds':await call_tool('GET','/budget/'+state['department'])}

def validate_node(state):
    intent=state['intent']
    result=quote(intent['items'],intent['budget'],intent['max_days'],state['products'],state['funds']['remaining'])
    result['retrieved_passages']=state['citations']
    return {'quote':result}

builder=StateGraph(Plan)
builder.add_node('retrieve_policy',policy_node)
builder.add_node('query_enterprise_tools',tools_node)
builder.add_node('validate_proposal',validate_node)
builder.add_edge(START,'retrieve_policy')
builder.add_edge('retrieve_policy','query_enterprise_tools')
builder.add_edge('query_enterprise_tools','validate_proposal')
builder.add_edge('validate_proposal',END)
planning_graph=builder.compile()

class Review(TypedDict, total=False):
    request_id: str
    version: int
    result: str

def review_node(state):
    answer=interrupt({'request_id':state['request_id'],'version':state['version'],'message':'Independent human review required.'})
    from .auth import users
    actor=next((u for _,u in users() if u['id']==answer.get('actor') and u['role']=='approver'),None)
    if not actor or answer.get('decision') not in ('approve','reject'):
        raise HTTPException(403,'An authorized approver is required.')
    desired='approved' if answer['decision']=='approve' else 'rejected'
    with db() as con:
        con.execute('BEGIN IMMEDIATE')
        req=get_request(con,state['request_id'])
        if not req or req['version']!=state['version']:
            raise HTTPException(409,'This approval belongs to an obsolete request version.')
        if req['owner']==actor['id']: raise HTTPException(403,'Self-approval is prohibited.')
        if req['status']==desired and req['data'].get('reviewed_by')==actor['id']:
            return {'result':desired}  # Replay-safe following a checkpoint write failure.
        if req['status']!='pending_approval' or not req['data']['quote']['ready']:
            raise HTTPException(409,'Only a valid pending proposal can be reviewed.')
        req['status']=desired
        req['data']['approved_version']=state['version'] if desired=='approved' else None
        req['data']['reviewed_by']=actor['id']
        save_request(con,req)
        audit(con,actor['id'],req['id'],f'{desired} version {state["version"]}')
    return {'result':desired}

def approval_graph(saver):
    graph=StateGraph(Review)
    graph.add_node('human_review',review_node)
    graph.add_edge(START,'human_review')
    graph.add_edge('human_review',END)
    return graph.compile(checkpointer=saver)

@asynccontextmanager
async def checkpoint_context():
    url=database_url()
    if url.startswith('postgresql'):
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
        async with AsyncPostgresSaver.from_conn_string(url.replace('postgresql+psycopg://','postgresql://')) as saver:
            await saver.setup()
            yield saver
    else:
        from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
        path=os.getenv('CHECKPOINT_PATH',str(ROOT/'data/checkpoints.sqlite3'))
        async with AsyncSqliteSaver.from_conn_string(path) as saver:
            await saver.setup()
            yield saver
