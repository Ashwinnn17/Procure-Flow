// Invoked only by scripts.live_workflow, after verified PostgreSQL isolation.
import { chromium, expect } from '@playwright/test'
import fs from 'node:fs'
const [phase, output] = process.argv.slice(2)
const base = process.env.PF_LIVE_BASE_URL
const stateFile = process.env.PF_LIVE_STATE
if (!/^pf_validation_[a-f0-9]{32}$/.test(process.env.PF_LIVE_SCHEMA || '') || !/^http:\/\/127\.0\.0\.1:\d+$/.test(base || '')) throw Error('Isolated runner configuration required')
const result = { passed: false, checks: [] }
let label = 'browser startup'
let browser
async function check(name, fn) { label = name; await fn(); result.checks.push({ name, passed: true }) }
async function login(page, account) {
  label = 'browser sign-in: '+account
  await page.goto(base)
  await page.getByLabel('Demo account').selectOption(account)
  await page.getByRole('button', { name: 'Enter workspace' }).click()
  await expect(page.getByRole('button', { name: 'Sign out / switch account' })).toBeVisible()
}
async function json(page, path, method = 'GET', data, expected = 200) {
  const session = await (await page.request.get(base+'/api/session')).json()
  const response = await page.request.fetch(base+'/api'+path, { method, data, headers: { Origin: base, 'X-CSRF-Token': session.csrf } })
  expect(response.status()).toBe(expected)
  return response.json()
}
async function send(page, message) {
  await page.getByLabel('Describe a request or ask a question').fill(message)
  const response = page.waitForResponse(r => r.url() === base+'/api/chat' && r.request().method() === 'POST', { timeout: 120000 })
  await page.getByRole('button', { name: 'Send message' }).click()
  const r = await response
  result.last_model_http_status = r.status()
  expect(r.status()).toBe(200)
  const data = await r.json()
  result.last_proposal = { kind:data.kind, mode:data.mode, intent:data.request?.data?.intent,
    total:data.request?.data?.quote?.total, retrieved_ids:data.request?.data?.quote?.retrieved_passages?.map(p=>p.id) }
  expect(data.mode).toBe(process.env.LLM_MODE)
  expect(data.kind).toBe('proposal')
  return data.request
}
async function reviewPage(page) {
  label = 'open Requests & approvals'
  await page.getByRole('button', { name: 'Requests & approvals', exact: false }).click()
  await expect(page.getByRole('button', { name: 'Refresh requests', exact: true })).toBeVisible()
}
async function clickMutation(page, name, suffix) {
  const response = page.waitForResponse(r => r.url().endsWith(suffix) && r.request().method() === 'POST')
  await page.getByRole('button', { name, exact: true }).click()
  const r = await response; expect(r.status()).toBe(200)
  return r.json()
}
function grounded(req, products, quantity, total) {
  expect(req.data.intent).toEqual({ items:[{category:'laptop',role:'developer',quantity}],budget:300000,max_days:7 })
  const q = req.data.quote
  expect(q.total).toBe(total)
  expect(q.lines.reduce((s,l) => s+l.total, 0)).toBe(total)
  expect(q.lines.reduce((s,l) => s+l.quantity, 0)).toBe(quantity)
  expect(q.retrieved_passages.map(p=>p.id)).toContain('POL-002')
  for (const l of q.lines) {
    const p = products.find(p=>p.id===l.product_id)
    expect(p).toBeTruthy(); expect(p.ram).toBeGreaterThanOrEqual(16); expect(p.ssd).toBeGreaterThanOrEqual(512)
    expect(l.unit_price).toBe(l.source==='internal' ? 0 : p.price)
    expect(l.total).toBe(l.quantity*l.unit_price)
    if(l.source!=='internal') { expect(['Northstar IT','Circuit Supply']).toContain(p.supplier); expect(p.lead_days).toBeLessThanOrEqual(7) }
  }
}
try {
  browser = await chromium.launch({headless:true})
  const page = await browser.newPage()
  const errors = []; page.on('pageerror', e => errors.push(e.name))
  if (phase === 'review') {
    await login(page, 'ashwin')
    const products = await json(page, '/catalogue')
    const budget = await json(page, '/budget')
    let req
    await check('compiled React creates grounded live-model proposal', async () => {
      expect(await page.locator('script[src^="/assets/"]').count()).toBeGreaterThan(0)
      req = await send(page, 'We need 5 developer laptops within INR 3 lakh, delivered within 7 days.')
      grounded(req,products,5,96000); expect(req.status).toBe('pending_approval')
    })
    const rid = req.id
    await check('requester cannot approve or submit without review', async () => {
      await json(page, `/requests/${rid}/decision`, 'POST', {version:1,decision:'approve'},403)
      await json(page, `/requests/${rid}/submit`, 'POST', {version:1},409)
    })
    const manager = await browser.newPage()
    await login(manager,'manager'); await reviewPage(manager)
    await clickMutation(manager,'Approve version 1','/decision')
    await check('natural-language revision invalidates approval and preserves budget/delivery/role', async () => {
      req = await send(page,'Change the laptop quantity to 4; keep the budget, developer role and delivery deadline unchanged.')
      grounded(req,products,4,48000); expect(req.version).toBe(2); expect(req.status).toBe('pending_approval')
      expect(req.data.approved_version).toBeUndefined(); expect(req.data.reviewed_by).toBeUndefined()
    })
    await check('stale decisions and submissions rejected', async () => {
      await json(manager, `/requests/${rid}/decision`, 'POST', {version:1,decision:'approve'},409)
      await json(manager, `/requests/${rid}/submit`, 'POST', {version:1},409)
    })
    // Restart with the version-2 interrupt already persisted, then resume it.
    fs.writeFileSync(stateFile, JSON.stringify({rid,req,products,budget}))
  } else {
    const state = JSON.parse(fs.readFileSync(stateFile,'utf8'))
    await login(page,'manager'); await reviewPage(page)
    if (phase === 'submit') {
      await check('pending review survives a backend process restart', async () => {
        expect(await json(page,`/requests/${state.rid}`)).toEqual(state.req)
        expect(state.req.version).toBe(2)
        expect(state.req.status).toBe('pending_approval')
      })
      await check('resume persisted review, reject, undo rejection, approve, undo approval, review again', async () => {
        let req = await clickMutation(page,'Reject version 2','/decision'); expect(req.status).toBe('rejected')
        req = await clickMutation(page,'Undo rejection','/undo-decision'); expect(req.version).toBe(3); expect(req.status).toBe('pending_approval')
        req = await clickMutation(page,'Approve version 3','/decision'); expect(req.status).toBe('approved')
        req = await clickMutation(page,'Undo approval','/undo-decision'); expect(req.version).toBe(4); expect(req.status).toBe('pending_approval')
        grounded(req,state.products,4,48000)
        expect(await json(page,'/catalogue')).toEqual(state.products); expect(await json(page,'/budget')).toEqual(state.budget)
        req = await clickMutation(page,'Approve version 4','/decision'); expect(req.status).toBe('approved')
      })
      await check('submission deducts stock and budget exactly once', async () => {
        state.req = await clickMutation(page,'Submit approved request','/submit'); expect(state.req.status).toBe('submitted')
        const repeated = await json(page,`/requests/${state.rid}/submit`,'POST',{version:4})
        expect(repeated).toEqual(state.req)
        const after = await json(page,'/catalogue')
        const expected = structuredClone(state.products)
        for (const l of state.req.data.quote.lines) expected.find(p=>p.id===l.product_id)[l.source==='internal'?'internal':'stock']-=l.quantity
        expect(after).toEqual(expected)
        expect((await json(page,'/budget')).remaining).toBe(state.budget.remaining-state.req.data.quote.total)
        await json(page,`/requests/${state.rid}/undo-decision`,'POST',{version:4},409)
        state.audit = await json(page,'/activity')
        const events=state.audit.map(a=>a.event)
        expect(events.filter(e=>e.startsWith('submitted:'))).toHaveLength(1)
        for(const pattern of ['proposal revised; prior approval invalidated','undid the rejection','undid the approval','approved version 4']) expect(events.some(e=>e.includes(pattern))).toBe(true)
        state.after=after; state.finalBudget=await json(page,'/budget')
      })
      fs.writeFileSync(stateFile,JSON.stringify(state))
    } else if (phase === 'persisted') {
      await check('final request, audit, stock and budget persist after second restart', async () => {
        expect(await json(page,`/requests/${state.rid}`)).toEqual(state.req)
        expect(await json(page,'/activity')).toEqual(state.audit)
        expect(await json(page,'/catalogue')).toEqual(state.after)
        expect(await json(page,'/budget')).toEqual(state.finalBudget)
        await expect(page.getByText('Simulated submission recorded. Budget and stock reserved.')).toBeVisible()
      })
    } else throw Error('Unknown phase')
  }
  await check('no browser JavaScript errors',async()=>expect(errors).toEqual([]))
  result.passed=true
} catch(e) {
  // No provider bodies, URLs with credentials, cookies, or full exception strings.
  const mismatch = e.matcherResult || {}
  const scalar = value => ['number','boolean'].includes(typeof value) ? value : typeof value === 'string' && value.length < 100 && !value.includes('://') ? value : undefined
  result.checks.push({name:label,passed:false,error_type:e.name,matcher:mismatch.name,
    expected:scalar(mismatch.expected),actual:scalar(mismatch.actual)})
} finally {
  if(browser) await browser.close()
  fs.writeFileSync(output,JSON.stringify(result,null,2))
}
if(!result.passed) process.exitCode=1
