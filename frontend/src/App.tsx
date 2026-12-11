import { useEffect, useRef, useState } from 'react'
import { api, ApiError, setCsrf } from './api'
import { EvidenceList, Products, RequestView, StructuredForm, money, statusText } from './components'
import type { Activity, ChatResponse, Config, Intent, Message, Metrics, ProcurementRequest, Product, Session } from './types'

const pages = ['Assistant', 'Requests & approvals', 'Catalogue', 'Company policies', 'Activity & metrics'] as const
type Page = typeof pages[number]
type Conversation = { id: number; title: string; messages: Message[]; request?: ProcurementRequest; clarification: boolean }
const fresh = (id: number): Conversation => ({ id, title: 'New conversation', messages: [], clarification: false })

export default function App() {
  const [config, setConfig] = useState<Config>()
  const [session, setSession] = useState<Session>()
  const [sessionChecked, setSessionChecked] = useState(false)
  const [page, setPage] = useState<Page>('Assistant')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const busyRef = useRef(false)
  const [loading, setLoading] = useState(false)
  const [notice, setNotice] = useState('')
  const [account, setAccount] = useState('')
  const [conversations, setConversations] = useState<Conversation[]>([fresh(1)])
  const [conversationId, setConversationId] = useState(1)
  const nextId = useRef(2)
  const [message, setMessage] = useState('')
  const [records, setRecords] = useState<ProcurementRequest[]>([])
  const [selected, setSelected] = useState<ProcurementRequest>()
  const [products, setProducts] = useState<Product[]>([])
  const [category, setCategory] = useState('all')
  const [policies, setPolicies] = useState<import('./types').Evidence[]>([])
  const [activity, setActivity] = useState<Activity[]>([])
  const [metrics, setMetrics] = useState<Metrics>()
  const [funds, setFunds] = useState<number>()
  const [uncertain, setUncertain] = useState<{ rid?: string }>()
  const [refresh, setRefresh] = useState(0)
  const epoch = useRef(0)
  // Preserve an operation key across failed/ambiguous attempts. A new
  // conversation, changed payload or successful next operation gets a new key.
  const creationKeys = useRef(new Map<string, string>())
  const active = conversations.find(c => c.id === conversationId)!
  const req = page === 'Assistant' ? active.request : selected

  function fail(e: unknown) {
    if (e instanceof ApiError && e.status === 401) { setSession(undefined); setCsrf(''); setMessage(''); setNotice(''); setConversations([fresh(nextId.current)]); setConversationId(nextId.current++); setSelected(undefined); setRecords([]); setProducts([]); setPolicies([]); setActivity([]); setMetrics(undefined); setFunds(undefined) }
    setError(e instanceof Error ? e.message : 'The request failed.')
  }
  useEffect(() => {
    let live = true
    api<Config>('/config').then(c => { if (live) { setConfig(c); setAccount(c.accounts[0]?.id ?? '') } }).catch(e => { if (live) fail(e) })
    api<Session>('/session').then(s => { if (live) { setSession(s); setCsrf(s.csrf) } }).catch(e => { if (live && (!(e instanceof ApiError) || e.status !== 401)) fail(e) }).finally(() => { if (live) setSessionChecked(true) })
    return () => { live = false }
  }, [])
  useEffect(() => {
    if (!session) return
    const generation = ++epoch.current
    setLoading(true); setError('')
    async function load() {
      try {
        if (page === 'Requests & approvals') {
          const list = await api<ProcurementRequest[]>('/requests')
          if (epoch.current === generation) { setRecords(list); setSelected(old => list.find(r => r.id === old?.id) ?? list[0]) }
        } else if (page === 'Catalogue') {
          const data = await api<Product[]>('/catalogue'); if (epoch.current === generation) setProducts(data)
        } else if (page === 'Company policies') {
          const data = await api<import('./types').Evidence[]>('/policies'); if (epoch.current === generation) setPolicies(data)
        } else if (page === 'Activity & metrics') {
          const [a, m] = await Promise.all([api<Activity[]>('/activity'), api<Metrics>('/metrics')]); if (epoch.current === generation) { setActivity(a); setMetrics(m) }
        } else {
          const data = await api<{ remaining: number }>('/budget'); if (epoch.current === generation) setFunds(data.remaining)
        }
      } catch (e) { if (epoch.current === generation) fail(e) }
      finally { if (epoch.current === generation) setLoading(false) }
    }
    void load()
    return () => { epoch.current++ }
  }, [session, page, refresh])

  function navigate(p: Page) { epoch.current++; setLoading(false); setPage(p); setError(''); setNotice('') }
  function selectRequest(request: ProcurementRequest) {
    epoch.current++
    setSelected(request)
    setError('')
  }
  function newConversation() { epoch.current++; const c = fresh(nextId.current++); setConversations(old => [...old, c]); setConversationId(c.id); setMessage(''); setError(''); setNotice(''); setLoading(false) }
  function updateRequest(r: ProcurementRequest) {
    setSelected(old => old?.id === r.id ? r : old)
    setRecords(old => old.map(x => x.id === r.id ? r : x))
    setConversations(old => old.map(c => c.request?.id === r.id ? { ...c, request: r } : c))
  }
  async function signIn() {
    if (busyRef.current || !sessionChecked) return
    busyRef.current = true; setBusy(true); setError('')
    try { const s = await api<Session>('/session', 'POST', { account_id: account }); setCsrf(s.csrf); setSession(s) }
    catch (e) { fail(e) } finally { busyRef.current = false; setBusy(false) }
  }
  async function signOut() {
    if (busyRef.current) return
    busyRef.current = true; setBusy(true)
    try { await api('/session', 'DELETE'); epoch.current++; setSession(undefined); setCsrf(''); setConversations([fresh(nextId.current)]); setConversationId(nextId.current++); setRecords([]); setSelected(undefined); setProducts([]); setPolicies([]); setActivity([]); setMetrics(undefined); setFunds(undefined); setMessage(''); setError(''); setNotice('') }
    catch (e) { fail(e) } finally { busyRef.current = false; setBusy(false) }
  }
  async function mutate<T = ChatResponse>(path: string, method: string, body: unknown, handle: (data: T) => void, rid?: string) {
    if (busyRef.current || uncertain) return
    busyRef.current = true; setBusy(true); setError(''); setNotice('')
    const generation = epoch.current
    const creation = method === 'POST' && !rid && (path === '/chat' || path === '/requests')
    const identity = JSON.stringify([session?.user.id, conversationId, path, body])
    let key = creation ? creationKeys.current.get(identity) : undefined
    if (creation && !key) { key = crypto.randomUUID(); creationKeys.current.set(identity, key) }
    try {
      const data = key ? await api<T>(path, method, body, key) : await api<T>(path, method, body)
      if (creation) creationKeys.current.delete(identity)
      if (epoch.current === generation) handle(data)
      else setNotice('The previous operation finished. Reopen its request from Requests & approvals to see the latest result.')
    } catch (e) {
      if (e instanceof ApiError && e.ambiguous) setUncertain({ rid })
      if (epoch.current === generation) {
        fail(e)
        if (e instanceof ApiError && e.status === 409 && rid) {
          try { const latest = await api<ProcurementRequest>('/requests/' + rid); if (epoch.current === generation) { updateRequest(latest); setNotice('Latest version loaded. Review it before trying again; your operation was not retried.') } }
          catch (refreshError) { if (epoch.current === generation) fail(refreshError) }
        }
      }
    } finally { busyRef.current = false; setBusy(false) }
  }
  function response(data: ChatResponse, userText: string) {
    setConversations(old => old.map(c => c.id === conversationId ? { ...c, title: c.messages.length ? c.title : userText.slice(0, 40), request: data.request ?? c.request, clarification: data.kind === 'clarification', messages: [...c.messages, { role: 'user', text: userText }, { role: 'assistant', text: data.message, response: data }] } : c))
    setMessage('')
  }
  function chat() {
    const text = message.trim(); if (!text) return
    // Only user statements can supply requirements; assistant examples are display-only.
    const context = active.clarification ? active.messages.filter(m => m.role === 'user').slice(-6).map(m => m.text) : []
    if (text.length + context.reduce((sum, value) => sum + value.length, 0) > 4000) { setError('Clarification context exceeds 4,000 characters. Use the structured form or start a new conversation.'); return }
    const editable = active.request && session?.user.role === 'requester' && active.request.owner === session.user.id
    void mutate('/chat', 'POST', { message: text, clarification_context: context, ...(editable ? { request_id: active.request!.id, expected_version: active.request!.version } : {}) }, data => response(data, text), active.request?.id)
  }
  function structured(body: Intent) {
    const current = active.request
    void mutate(current ? `/requests/${current.id}?version=${current.version}` : '/requests', current ? 'PUT' : 'POST', body, data => response(data, current ? 'Revised from structured request form.' : 'Created from structured request form.'), current?.id)
  }
  function action(choice: string) {
    if (!req) return
    const endpoint = choice === 'undo' ? 'undo-decision' : choice === 'submit' ? 'submit' : 'decision'
    void mutate<ProcurementRequest>(`/requests/${req.id}/${endpoint}`, 'POST', { version: req.version, ...(endpoint === 'decision' ? { decision: choice } : {}) }, latest => {
      updateRequest(latest); setNotice(choice === 'undo' ? `Decision undone. Version ${latest.version} is pending approval; items and totals are unchanged.` : 'Current request status: ' + statusText(latest.status) + '.')
      if (choice === 'undo') {
        const event = latest.data.history.at(-1)
        if (event) setConversations(old => old.map(c => c.request?.id === latest.id ? { ...c, messages: [...c.messages, event] } : c))
      }
    }, req.id)
  }
  async function reconcile() {
    if (busyRef.current) return
    busyRef.current = true; setBusy(true); setError('')
    const generation = epoch.current
    try {
      const list = await api<ProcurementRequest[]>('/requests')
      const latest = uncertain?.rid ? await api<ProcurementRequest>('/requests/' + uncertain.rid) : undefined
      if (epoch.current === generation) { setRecords(list); if (latest) updateRequest(latest); setUncertain(undefined); setNotice('Current status fetched. Check the request list before repeating an operation; a timed-out operation may still finish.'); if (!latest) navigate('Requests & approvals') }
    } catch (e) { if (epoch.current === generation) fail(e) }
    finally { busyRef.current = false; setBusy(false) }
  }
  function revise() {
    if (!selected) return
    const c: Conversation = { id: nextId.current++, title: selected.id, request: selected, messages: selected.data.history, clarification: false }
    setConversations(old => [...old, c]); setConversationId(c.id); setMessage(''); navigate('Assistant')
  }
  const disabled = busy || !!uncertain
  return <div className="workspace"><a className="skip" href="#main">Skip to content</a><aside className="sidebar"><div className="brand"><span className="brand-mark">P</span><div>ProcureFlow<small>PROCUREMENT WORKSPACE</small></div></div><p className="project">Incedo mini project</p><nav aria-label="Workspace">{pages.map((p, i) => <button key={p} className={page === p ? 'nav active' : 'nav'} aria-current={page === p ? 'page' : undefined} onClick={() => navigate(p)}><span aria-hidden="true">{['◈','▤','▦','§','◷'][i]}</span>{p}</button>)}</nav><div className="sidebar-bottom"><strong>{session?.user.name ?? 'Welcome'}</strong>{session && <><p>{session.user.department} · {session.user.role}</p><button className="secondary" disabled={busy} onClick={() => void signOut()}>Sign out / switch account</button></>}<p>Synthetic company data.<br/>Simulated submissions only.</p><small>Interpreter: {config?.llm_mode ?? 'Loading…'}</small>{config?.llm_mode === 'demo' && <small>Limited offline parser · no AI calls</small>}</div></aside>
    <main id="main"><header className="page-header"><div><p className="eyebrow">IT PROCUREMENT</p><h1>{page === 'Assistant' ? 'Equip your team. Keep control.' : page}</h1><p className="muted">Policy-informed planning, with independent human approval.</p></div>{session && <span className="badge">{config?.demo ? 'Demo workspace' : 'Workspace'}</span>}</header>
      {error && <div className="notice error" role="alert">{error}<button className="secondary" onClick={() => config ? setRefresh(x => x + 1) : window.location.reload()}>Reload data</button></div>}
      {notice && <p className="notice" role="status">{notice}</p>}
      {!config && !error && <p role="status">Connecting to ProcureFlow…</p>}
      {config && !session && <section className="card login"><h2>{config.demo ? 'Choose a demo account' : 'Browser sign-in unavailable'}</h2>{config.demo ? <><p>Fictional identities for this local mini project. Use a requester to plan and an independent approver to review.</p><label>Demo account<select value={account} onChange={e => setAccount(e.target.value)}>{config.accounts.map(a => <option key={a.id} value={a.id}>{a.name} · {a.role}</option>)}</select></label><button disabled={busy || !account || !sessionChecked} onClick={() => void signIn()}>Enter workspace</button></> : <p>Demo identity selection is disabled in production. An organizational identity provider must be integrated for browser access. Existing authenticated API clients remain available.</p>}</section>}
      {session && <>{(busy || loading) && <p role="status" className="notice">{busy ? 'Waiting for the backend. Do not repeat this operation.' : 'Loading current data…'}</p>}{uncertain && <div className="notice warning" role="alert"><p>Confirm the current request status before taking another action. No operation will be automatically retried.</p><button disabled={busy} onClick={() => void reconcile()}>Refresh current status</button></div>}
        {page === 'Assistant' && <><div className="row spread toolbar"><label>Conversation<select value={conversationId} onChange={e => { epoch.current++; setConversationId(Number(e.target.value)); setMessage(''); setError(''); setLoading(false) }}>{conversations.map(c => <option key={c.id} value={c.id}>{c.title} · {c.id}</option>)}</select></label><button className="secondary" onClick={newConversation}>New conversation</button></div><p className="muted">Conversations stay in this tab until sign-out or reload. Saved requests remain available in Requests & approvals.</p>{funds !== undefined && <p className="funds">Department funds available <strong>{money(funds)}</strong></p>}<section className="card conversation" aria-label="Conversation history">{!active.messages.length && <div className="empty"><h2>What does your team need?</h2><p>Try “5 developer laptops within ₹3 lakh”, compare monitors, or ask about supplier policy.</p></div>}{active.messages.map((m, i) => <article className={'message ' + m.role} key={i}><small>{m.role === 'user' ? 'You' : 'ProcureFlow'}</small><p>{m.text}</p>{m.response?.products && <Products items={m.response.products}/>} {!!m.response?.citations?.length && <EvidenceList items={m.response.citations}/>}</article>)}<form className="composer" onSubmit={e => { e.preventDefault(); chat() }}><label htmlFor="message">{active.clarification ? 'Reply to the clarification' : 'Describe a request or ask a question'}</label><textarea id="message" rows={3} maxLength={4000} value={message} onChange={e => setMessage(e.target.value)} required disabled={disabled || active.request?.status === 'submitted'}/><div className="row spread"><small>Requirements are checked by the backend.</small><button disabled={disabled || !message.trim() || active.request?.status === 'submitted'}>Send message</button></div></form>{active.request?.status === 'submitted' && <p>This request is immutable. Start a new conversation for another request.</p>}</section>{session.user.role === 'requester' && (!active.request || (active.request.owner === session.user.id && active.request.status !== 'submitted')) && <details className="card"><summary>Structured request form</summary><StructuredForm key={active.id + ':' + (active.request?.version ?? 0)} initial={active.request?.data.intent} disabled={disabled} submit={structured}/></details>}{active.request && <RequestView req={active.request} user={session.user} disabled={disabled} action={action}/>}</>}
        {page === 'Requests & approvals' && <><div className="row spread toolbar"><p>Review exact versions before approval or submission.</p><button className="secondary" disabled={busy || loading} onClick={() => setRefresh(x => x + 1)}>Refresh requests</button></div>{!loading && !records.length && <div className="card empty">No requests yet. Create a proposal in Assistant.</div>}{!!records.length && <><div className="card table-wrap"><table><caption>Requests visible to your account</caption><thead><tr><th>Reference</th><th>Owner</th><th>Status</th><th>Version</th><th>Estimate</th></tr></thead><tbody>{records.map(r => <tr key={r.id} className="request-row" aria-selected={selected?.id === r.id} onClick={() => selectRequest(r)}><td><button className="link" aria-pressed={selected?.id === r.id} onClick={event => { event.stopPropagation(); selectRequest(r) }}>{r.id}</button></td><td>{r.owner}</td><td><span className={'badge ' + r.status}>{statusText(r.status)}</span></td><td>{r.version}</td><td>{money(r.data.quote.total)}</td></tr>)}</tbody></table></div>{selected && <RequestView req={selected} user={session.user} disabled={disabled} action={action} revise={revise}/>}</>}</>}
        {page === 'Catalogue' && <section className="card"><label>Category<select value={category} onChange={e => setCategory(e.target.value)}>{['all','laptop','monitor','keyboard','mouse','dock'].map(c => <option key={c}>{c}</option>)}</select></label><Products items={products.filter(p => category === 'all' || p.category === category)}/></section>}
        {page === 'Company policies' && <section className="card"><p>Synthetic policies for the mini project. These are not Incedo policies.</p><EvidenceList items={policies}/></section>}
        {page === 'Activity & metrics' && <>{metrics && <div className="card"><div className="stats"><div><span>Chat runs</span><strong>{metrics.runs}</strong></div><div><span>Completed without error</span><strong>{metrics.successes}</strong></div><div><span>Mean latency</span><strong>{Math.round(metrics.average_ms)} ms</strong></div></div><p className="muted">Operational counters, not an accuracy score.</p></div>}<div className="card table-wrap"><table><caption>Recent activity (up to 100 events)</caption><thead><tr><th>Time</th><th>Actor</th><th>Request</th><th>Event</th></tr></thead><tbody>{activity.map(a => <tr key={a.id}><td>{new Date(a.created).toLocaleString()}</td><td>{a.actor}</td><td>{a.request_id}</td><td>{a.event}</td></tr>)}</tbody></table>{!activity.length && <p>No activity recorded.</p>}</div></>}
      </>}
      <footer>ProcureFlow · Incedo mini project · Synthetic policies, inventory and budgets</footer>
    </main></div>
}
