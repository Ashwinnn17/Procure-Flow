"""Streamlit frontend. All permissions and purchasing decisions are enforced by FastAPI."""
import json
import os
from pathlib import Path
import httpx
import streamlit as st
from dotenv import load_dotenv
load_dotenv(Path(__file__).parent/'.env')
API=os.getenv('BACKEND_URL','http://127.0.0.1:8000')
st.set_page_config(page_title='ProcureFlow | IT procurement',page_icon='◈',layout='wide')
st.markdown('''<style>.stApp {background:#f7f9fc} h1,h2,h3 {color:#142c43}
[data-testid="stSidebar"] {background:#eaf0f6} .stMetric {background:white;padding:16px;border-radius:12px}
.block-container {padding-top:2rem} </style>''',unsafe_allow_html=True)

def api(method,path,body=None,anonymous=False):
    try:
        headers={} if anonymous else {'Authorization':'Bearer '+st.session_state.get('token','')}
        response=httpx.request(method,API+path,json=body,headers=headers,timeout=120,trust_env=False)
        response.raise_for_status()
        return response.json()
    except httpx.HTTPStatusError as exc:
        try: detail=exc.response.json().get('detail','Request failed')
        except ValueError: detail='Backend returned an error.'
        st.error(str(detail)); return None
    except httpx.RequestError:
        st.error('Cannot reach the backend. Start FastAPI on port 8000 and check BACKEND_URL.'); return None

config=api('GET','/api/config',anonymous=True)
if config is None: st.stop()
with st.sidebar:
    st.title('◈ ProcureFlow')
    st.caption('IT PROCUREMENT WORKSPACE')
    if config['demo']:
        st.info('Demo accounts · fictional company data')
        # Tokens stay in this server-side Streamlit process, never in API config.
        from app.auth import users
        accounts=[dict(**u,token=t) for t,u in users()]
        chosen=st.selectbox('Signed in as',accounts,format_func=lambda a:a['name']+' · '+a['role'])
        token=chosen['token']
    else:
        token=st.text_input('Access token',type='password')
    if token!=st.session_state.get('token'):
        st.session_state.clear();st.session_state.token=token
    page=st.radio('Workspace',['Assistant','Requests & approvals','Catalogue','Company policies','Activity & metrics'])
    st.caption('Interpreter: '+config['llm_mode'])
    if config['llm_mode']=='demo': st.caption('Limited offline parser. Use the structured form for precise edits. No AI API calls.')
    st.divider()
    st.caption('Purchases require independent approval. Submission creates a simulated request, never a real order.')
user=api('GET','/api/me')
if not user: st.stop()


def sources(passages):
    for p in passages:
        with st.expander(p['id']+' · '+p['title']): st.write(p['text'])

def render_request(req):
    st.subheader(req['id'])
    st.caption(f"Version {req['version']} · {req['status'].replace('_',' ').title()} · {req['department']} · Requested by {req['owner']}")
    q=req['data']['quote']
    c1,c2,c3=st.columns(3)
    c1.metric('New purchase estimate',f"₹{q['total']:,}")
    c2.metric('Internal units reused',sum(l['quantity'] for l in q['lines'] if l['source']=='internal'))
    c3.metric('Request budget','Not supplied' if q['budget'] is None else f"₹{q['budget']:,}")
    if q['lines']: st.json(q['lines'])
    for blocker in q['blockers']: st.warning(blocker)
    if req['status']=='submitted': st.success('Submitted. Budget and stock reserved. Reference: '+req['id'])
    if user['role']=='approver' and req['status']=='pending_approval':
        st.write('Review the exact items, quantities, cost and policy evidence before approving.')
        yes,no=st.columns(2)
        if yes.button('Approve this version',type='primary',key='approve'+req['id']):
            if api('POST',f"/api/requests/{req['id']}/decision",{'version':req['version'],'decision':'approve'}): st.rerun()
        if no.button('Reject this version',key='reject'+req['id']):
            if api('POST',f"/api/requests/{req['id']}/decision",{'version':req['version'],'decision':'reject'}): st.rerun()
    if user['role']=='approver' and req['owner']!=user['id'] and req['data'].get('reviewed_by')==user['id'] and req['status'] in ('approved','rejected'):
        st.caption('Undo creates a new version awaiting review, keeping the same items and totals.')
        if st.button('Undo approval' if req['status']=='approved' else 'Undo rejection',key='undo'+req['id']):
            if api('POST',f"/api/requests/{req['id']}/undo-decision",{'version':req['version']}): st.rerun()
    if req['status']=='approved':
        if st.button('Submit approved request',type='primary',key='submit'+req['id']):
            if api('POST',f"/api/requests/{req['id']}/submit",{'version':req['version']}): st.rerun()
    with st.expander('Workflow trace'):
        for step in req['data']['trace']: st.write('**'+step['step']+'** — '+step['detail'])
    with st.expander('Policy evidence'):
        st.caption('Enforced rules')
        sources(q['citations'])
        st.caption('Retrieved passages')
        sources(q.get('retrieved_passages',[]))
    st.download_button('Download structured response',json.dumps(req,indent=2),req['id']+'.json',mime='application/json',key='download'+req['id'])


def structured_form(current=None):
    intent=current['data']['intent'] if current else {}
    with st.form('structured',clear_on_submit=False):
        st.write('Specify total desired quantities. A revision replaces the full equipment list.')
        existing_roles={i.get('role','general') for i in intent.get('items',[])}
        if len(existing_roles)>1: st.warning('This form replaces mixed-role items with the single selected standard. Use chat to preserve a mixed-role bundle.')
        roles=['general','developer','designer']
        initial_role=next(iter(existing_roles)) if len(existing_roles)==1 else 'general'
        role=st.selectbox('Equipment standard',roles,index=roles.index(initial_role))
        quantities={}
        cols=st.columns(5)
        for col,cat in zip(cols,['laptop','monitor','keyboard','mouse','dock']):
            initial=sum(i['quantity'] for i in intent.get('items',[]) if i['category']==cat)
            quantities[cat]=col.number_input(cat.title(),min_value=0,max_value=100,value=initial,step=1)
        budget=st.number_input('Total budget (INR, tax and delivery included)',min_value=0,max_value=100000000,value=int(intent['budget']) if intent.get('budget') is not None else 300000,step=1000)
        constrain=st.checkbox('Set a maximum delivery time',value=intent.get('max_days') is not None)
        days=st.number_input('Maximum calendar days',min_value=0,max_value=365,value=intent['max_days'] if intent.get('max_days') is not None else 7)
        submitted=st.form_submit_button('Build revised proposal' if current else 'Build proposal',type='primary')
    if submitted:
        items=[dict(category=c,quantity=q,role=role) for c,q in quantities.items() if q]
        if not items: st.warning('Add at least one item.');return
        body=dict(items=items,budget=budget,max_days=days if constrain else None)
        path=f"/api/requests/{current['id']}?version={current['version']}" if current else '/api/requests'
        result=api('PUT' if current else 'POST',path,body)
        if result:
            st.session_state.active=result['request']['id'];st.rerun()

if page=='Assistant':
    st.title('Equip your team. Keep control.')
    st.write('Plan equipment requests with policy evidence, inventory checks and human approval.')
    if st.button('Start a new conversation'):
        st.session_state.pop('active',None);st.session_state.pop('last_response',None);st.rerun()
    active=st.session_state.get('active')
    req=api('GET','/api/requests/'+active) if active else None
    if req:
        for message in req['data'].get('history',[]):
            with st.chat_message(message['role']): st.write(message['text'])
        render_request(req)
    else:
        st.info('Try: “5 developer laptops within ₹3 lakh” · “Onboard 3 developers within ₹4 lakh” · “Compare monitors” · “What is the supplier policy?”')
    response=st.session_state.get('last_response')
    if response and response['kind'] not in ('proposal','status'):
        st.write(response['message'])
        if response.get('products'): st.dataframe(response['products'],hide_index=True,width='stretch')
        sources(response.get('citations',[]))
    if user['role']=='requester' and (not req or req['status']!='submitted'):
        with st.expander('Structured request form (no LLM required)'): structured_form(req)
    message=st.chat_input('Describe your request, ask a question, or revise this proposal')
    if message:
        body={'message':message}
        if req and user['role']=='requester': body.update(request_id=req['id'],expected_version=req['version'])
        with st.spinner('Checking requirements and company data…'): result=api('POST','/api/chat',body)
        if result:
            st.session_state.last_response=result
            if result.get('request'): st.session_state.active=result['request']['id']
            st.rerun()
elif page=='Requests & approvals':
    st.title('Requests & approvals')
    if st.button('Refresh requests'): st.rerun()
    records=api('GET','/api/requests')
    if records:
        rid=st.selectbox('Request',records,format_func=lambda r:r['id']+' · '+r['status']+' · '+r['owner'])
        render_request(rid)
        if rid['owner']==user['id'] and rid['status']!='submitted':
            if st.button('Continue or revise in Assistant'):
                st.session_state.active=rid['id'];st.info('Select Assistant in the sidebar to continue this request.')
    else: st.info('No requests yet. Create a proposal in Assistant.')
elif page=='Catalogue':
    st.title('Equipment catalogue')
    st.caption('Fictional suppliers and products. All prices are INR inclusive of simulated taxes and delivery.')
    products=api('GET','/api/catalogue')
    if products:
        category=st.selectbox('Category',['all','laptop','monitor','keyboard','mouse','dock'])
        rows=[dict(**p,approved_supplier=p['supplier'] in ('Northstar IT','Circuit Supply')) for p in products if category=='all' or p['category']==category]
        st.dataframe(rows,hide_index=True,width='stretch')
elif page=='Company policies':
    st.title('Company knowledge')
    st.caption('Synthetic policies for the mini project. These are not Incedo policies.')
    policies=api('GET','/api/policies')
    if policies: sources(policies)
else:
    st.title('Activity & metrics')
    metrics=api('GET','/api/metrics')
    if metrics:
        a,b,c=st.columns(3);a.metric('Chat runs',metrics['runs']);b.metric('Completed without error',metrics['successes']);c.metric('Mean latency',f"{metrics['average_ms']:.0f} ms")
        st.caption('Operational counters, not an accuracy score. Run the evaluation script for scenario-level correctness metrics.')
    activity=api('GET','/api/activity')
    if activity: st.dataframe(activity,hide_index=True,width='stretch')
