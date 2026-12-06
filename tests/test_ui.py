from pathlib import Path
import httpx
from streamlit.testing.v1 import AppTest

def test_streamlit_request_review_submit(client,monkeypatch):
    def request(method,url,json=None,headers=None,**kwargs):
        return client.request(method,httpx.URL(url).raw_path.decode(),json=json,headers=headers)
    monkeypatch.setattr(httpx,'request',request)
    app=AppTest.from_file(str(Path(__file__).parents[1]/'ui.py'),default_timeout=20).run()
    assert not app.exception and not app.error
    app.chat_input[0].set_value('5 developer laptops within ₹3 lakh').run()
    assert not app.exception and len(app.metric)==3
    manager={'id':'manager','name':'Procurement manager','role':'approver','department':'Engineering','token':'demo-approver'}
    app.sidebar.selectbox[0].set_value(manager).run()
    app.sidebar.radio[0].set_value('Requests & approvals').run()
    next(b for b in app.button if b.label=='Approve this version').click().run()
    next(b for b in app.button if b.label=='Undo approval').click().run()
    next(b for b in app.button if b.label=='Reject this version').click().run()
    next(b for b in app.button if b.label=='Undo rejection').click().run()
    next(b for b in app.button if b.label=='Approve this version').click().run()
    next(b for b in app.button if b.label=='Submit approved request').click().run()
    assert not app.exception and app.success
    app.sidebar.radio[0].set_value('Catalogue').run()
    assert not app.exception and app.dataframe
    app.sidebar.radio[0].set_value('Company policies').run()
    assert not app.exception and len(app.expander)==7
    app.sidebar.radio[0].set_value('Activity & metrics').run()
    assert not app.exception and len(app.metric)==3
