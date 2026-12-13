import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, it, vi } from 'vitest'
import App from './App'
import { api, ApiError } from './api'
import type { ProcurementRequest } from './types'
vi.mock('./api', async original => ({ ...await original<typeof import('./api')>(), api: vi.fn() }))
const mocked = vi.mocked(api)
const user = { id: 'ashwin', name: 'Ashwin', department: 'Engineering', role: 'requester' }
const req: ProcurementRequest = { id:'PR-1234ABCD',owner:'ashwin',department:'Engineering',version:1,status:'pending_approval',updated:'2026-12-02',data:{intent:{items:[{category:'laptop',role:'developer',quantity:1}],budget:100000,max_days:null},quote:{lines:[],total:0,budget:100000,department_remaining:1500000,ready:true,blockers:[],citations:[]},trace:[],history:[]} }
beforeEach(() => {
  mocked.mockReset()
  mocked.mockImplementation(async path => {
    if (path === '/config') return { demo:true,llm_mode:'gemini',accounts:[user] }
    if (path === '/session') return { user,csrf:'test-csrf' }
    if (path === '/budget') return { remaining:1500000 }
    if (path === '/requests') return [req]
    throw new Error('Unexpected API path: ' + path)
  })
})
async function start() { const u = userEvent.setup(); render(<App/>); await screen.findByText('Department funds available'); return u }
it.each(['/chat','/requests'])('reuses a creation key after a timeout and changes it for a new conversation: %s', async path => {
  const u = await start()
  const base = mocked.getMockImplementation()!
  const keys: (string | undefined)[] = []
  mocked.mockImplementation(async (url, method, body, key) => {
    if (url === path && method === 'POST') {
      keys.push(key)
      if (keys.length === 1) throw new ApiError('Timed out',0,true)
      return {kind:'proposal',message:'Recovered proposal.',request:req}
    }
    return base(url,method,body)
  })
  async function send(first = false) {
    if (path === '/chat') {
      if (first) await u.type(screen.getByLabelText('Describe a request or ask a question'),'3 keyboards within INR 0')
      await u.click(screen.getByRole('button',{name:'Send message'}))
    } else {
      if (!screen.getByText('Structured request form').closest('details')?.open) await u.click(screen.getByText('Structured request form'))
      await u.click(screen.getByRole('button',{name:'Build proposal'}))
    }
  }
  await send(true)
  await screen.findByText('Timed out')
  expect(keys).toHaveLength(1)
  await u.click(screen.getByRole('button',{name:/Refresh current status/}))
  await screen.findByRole('button',{name:'Revise in Assistant'})
  await u.click(screen.getByRole('button',{name:'Assistant'}))
  await screen.findByText('Department funds available')
  await send()
  await screen.findByText('Recovered proposal.')
  expect(keys[0]).toBeTruthy()
  expect(keys[1]).toBe(keys[0])
  await u.click(screen.getByRole('button',{name:'New conversation'}))
  await send(true)
  await waitFor(() => expect(keys).toHaveLength(3))
  expect(keys[2]).not.toBe(keys[0])
})
it('carries clarification context, creates and revises the exact request version', async () => {
  const u = await start()
  const base = mocked.getMockImplementation()!
  let calls = 0
  mocked.mockImplementation(async (path, method, body) => {
    if (path !== '/chat') return base(path,method,body)
    calls++
    if (calls === 1) return { kind:'clarification',message:'How many laptops?' }
    if (calls === 2) { expect(body).toMatchObject({message:'2 developer laptops within INR 100000',clarification_context:['I need laptops']}); expect(JSON.stringify(body)).not.toContain('How many laptops?'); return {kind:'proposal',message:'Proposal ready.',request:req} }
    expect(body).toMatchObject({request_id:req.id,expected_version:1})
    return {kind:'proposal',message:'Revised.',request:{...req,version:2}}
  })
  await u.type(screen.getByLabelText('Describe a request or ask a question'),'I need laptops')
  await u.click(screen.getByRole('button',{name:'Send message'}))
  await screen.findByText('How many laptops?')
  await u.type(screen.getByLabelText('Reply to the clarification'),'2 developer laptops within INR 100000')
  await u.click(screen.getByRole('button',{name:'Send message'}))
  await screen.findByText('Proposal ready.')
  expect(screen.queryByRole('button',{name:'Approve version 1'})).not.toBeInTheDocument()
  await u.type(screen.getByLabelText('Describe a request or ask a question'),'quantity 3')
  await u.click(screen.getByRole('button',{name:'Send message'}))
  await screen.findByText(/Version 2 ·/)
})
it('does not attach a late response to a new conversation', async () => {
  const u = await start()
  let resolve!: (data: unknown) => void
  mocked.mockImplementationOnce(() => new Promise(r => { resolve = r }))
  await u.type(screen.getByLabelText('Describe a request or ask a question'),'old request')
  await u.click(screen.getByRole('button',{name:'Send message'}))
  await u.click(screen.getByRole('button',{name:'New conversation'}))
  resolve({kind:'proposal',message:'Old result',request:req})
  await screen.findByText(/previous operation finished/)
  expect(screen.queryByText(req.id)).not.toBeInTheDocument()
  expect(screen.queryByText('Old result')).not.toBeInTheDocument()
})
it('loads the latest version after conflict without retrying the mutation', async () => {
  const u = await start()
  await u.click(screen.getByRole('button',{name:/Requests & approvals/}))
  await screen.findByRole('button',{name:'Revise in Assistant'})
  await u.click(screen.getByRole('button',{name:'Revise in Assistant'}))
  await waitFor(() => expect(screen.queryByText('Loading current data…')).not.toBeInTheDocument())
  const base = mocked.getMockImplementation()!
  mocked.mockImplementation(async (path, method, body) => {
    if (path === '/chat') throw new ApiError('Request version changed.',409)
    if (path === '/requests/' + req.id) return {...req,version:2}
    return base(path,method,body)
  })
  await u.type(screen.getByLabelText('Describe a request or ask a question'),'quantity 4')
  await u.click(screen.getByRole('button',{name:'Send message'}))
  await screen.findByText(/Version 2 ·/)
  expect(mocked.mock.calls.filter(c => c[0] === '/chat')).toHaveLength(1)
})
it('blocks repeated approval clicks and reconciles an ambiguous write before allowing action', async () => {
  const base = mocked.getMockImplementation()!
  mocked.mockImplementation(async (path, method, body) => path === '/session' ? {user:{...user,id:'manager',role:'approver'},csrf:'x'} : base(path,method,body))
  const u = await start()
  await u.click(screen.getByRole('button',{name:/Requests & approvals/}))
  const button = await screen.findByRole('button',{name:'Approve version 1'})
  mocked.mockImplementation(async (path, method, body) => {
    if (path.endsWith('/decision')) throw new ApiError('Timed out',0,true)
    if (path === '/requests/' + req.id) return {...req,status:'approved'}
    return base(path,method,body)
  })
  await u.dblClick(button)
  expect(mocked.mock.calls.filter(c => c[0].endsWith('/decision'))).toHaveLength(1)
  expect(button).toBeDisabled()
  await u.click(screen.getByRole('button',{name:'Refresh current status'}))
  await screen.findByRole('button',{name:'Submit approved request'})
  expect(mocked.mock.calls.some(c => c[0] === '/requests/' + req.id && !c[1])).toBe(true)
})
it('sends structured rows without flattening mixed standards', async () => {
  const u = await start()
  await u.click(screen.getByText('Structured request form'))
  await u.click(screen.getByRole('button',{name:'Add equipment'}))
  await u.selectOptions(screen.getByLabelText('Standard 2'),'designer')
  mocked.mockImplementationOnce(async (_path, _method, body) => {
    expect(body).toMatchObject({items:[{category:'laptop',role:'developer',quantity:1},{category:'monitor',role:'designer',quantity:1}]})
    return {kind:'proposal',message:'Built.',request:req}
  })
  await u.click(screen.getByRole('button',{name:'Build proposal'}))
  await screen.findByText('Built.')
  expect(within(screen.getByRole('table')).getByText('Unit price')).toBeInTheDocument()
})
it('clears private view data and unsent text when the session expires', async () => {
  const u = await start()
  await u.type(screen.getByLabelText('Describe a request or ask a question'),'private draft')
  mocked.mockRejectedValueOnce(new ApiError('Session expired. Sign in again.',401))
  await u.click(screen.getByRole('button',{name:'Send message'}))
  await screen.findByRole('button',{name:'Enter workspace'})
  expect(screen.queryByText('Department funds available')).not.toBeInTheDocument()
  await u.click(screen.getByRole('button',{name:'Enter workspace'}))
  await screen.findByText('Department funds available')
  expect(screen.getByLabelText('Describe a request or ask a question')).toHaveValue('')
})
it('does not overwrite a newly selected request with an older approval response', async () => {
  const second = {...req,id:'PR-ABCD1234'}
  const base = mocked.getMockImplementation()!
  let resolve!: (data: unknown) => void
  mocked.mockImplementation(async (path, method, body) => {
    if (path === '/session') return {user:{...user,id:'manager',role:'approver'},csrf:'x'}
    if (path === '/requests') return [req,second]
    if (path.endsWith('/decision')) return new Promise(r => { resolve = r })
    return base(path,method,body)
  })
  const u = await start()
  await u.click(screen.getByRole('button',{name:/Requests & approvals/}))
  await u.click(await screen.findByRole('button',{name:'Approve version 1'}))
  await u.click(screen.getByRole('button',{name:second.id}))
  resolve({...req,status:'approved'})
  await screen.findByText(/previous operation finished/)
  expect(screen.getByRole('heading',{name:second.id})).toBeInTheDocument()
  expect(screen.queryByRole('button',{name:'Submit approved request'})).not.toBeInTheDocument()
})
it('selects a request by clicking a non-reference cell and retains keyboard selection', async () => {
  const second = {...req,id:'PR-ABCD1234',owner:'priya'}
  const base = mocked.getMockImplementation()!
  mocked.mockImplementation(async (path, method, body) => path === '/requests' ? [req,second] : base(path,method,body))
  const u = await start()
  await u.click(screen.getByRole('button',{name:/Requests & approvals/}))
  await u.click(await screen.findByRole('cell',{name:'priya'}))
  expect(screen.getByRole('heading',{name:second.id})).toBeInTheDocument()
  expect(screen.getByRole('button',{name:second.id})).toHaveAttribute('aria-pressed','true')
  screen.getByRole('button',{name:req.id}).focus()
  await u.keyboard('{Enter}')
  expect(screen.getByRole('heading',{name:req.id})).toBeInTheDocument()
})
it.each(['approved','rejected'])('undoes an %s decision and updates the list and review controls', async status => {
  const reviewed = {...req,status,data:{...req.data,reviewed_by:'manager'}}
  const reopened = {...req,version:2}
  const base = mocked.getMockImplementation()!
  mocked.mockImplementation(async (path,method,body) => {
    if (path === '/session') return {user:{...user,id:'manager',role:'approver'},csrf:'x'}
    if (path === '/requests') return [reviewed]
    if (path.endsWith('/undo-decision')) {
      expect(method).toBe('POST')
      expect(body).toEqual({version:1})
      return reopened
    }
    return base(path,method,body)
  })
  const u = await start()
  await u.click(screen.getByRole('button',{name:/Requests & approvals/}))
  const button = await screen.findByRole('button',{name:status === 'approved' ? 'Undo approval' : 'Undo rejection'})
  await u.dblClick(button)
  await screen.findByRole('button',{name:'Approve version 2'})
  expect(screen.queryByRole('button',{name:'Submit approved request'})).not.toBeInTheDocument()
  expect(screen.queryByRole('button',{name:/Undo (approval|rejection)/})).not.toBeInTheDocument()
  expect(screen.getAllByText('pending approval')).toHaveLength(2)
  expect(mocked.mock.calls.filter(c => c[0].endsWith('/undo-decision'))).toHaveLength(1)
})
it.each(['requester','another-reviewer','submitted'])('hides undo for %s', async scenario => {
  const base = mocked.getMockImplementation()!
  mocked.mockImplementation(async (path,method,body) => {
    if (path === '/session') return {user:scenario === 'requester' ? user : {...user,id:'manager',role:'approver'},csrf:'x'}
    if (path === '/requests') return [{...req,status:scenario === 'submitted' ? 'submitted' : 'approved',data:{...req.data,reviewed_by:scenario === 'another-reviewer' ? 'other' : 'manager'}}]
    return base(path,method,body)
  })
  const u = await start()
  await u.click(screen.getByRole('button',{name:/Requests & approvals/}))
  await screen.findByRole('heading',{name:req.id})
  expect(screen.queryByRole('button',{name:/Undo (approval|rejection)/})).not.toBeInTheDocument()
})
