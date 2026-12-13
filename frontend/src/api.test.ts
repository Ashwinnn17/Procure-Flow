import { afterEach, expect, it, vi } from 'vitest'
import { api, setCsrf } from './api'
afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers() })
it('sends the caller-provided creation identity', async () => {
  const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify({ok:true})))
  vi.stubGlobal('fetch',fetcher)
  await api('/requests','POST',{budget:0},'operation-123')
  expect(fetcher).toHaveBeenCalledWith('/api/requests',expect.objectContaining({headers:expect.objectContaining({'Idempotency-Key':'operation-123'})}))
})
it('uses same-origin cookies and CSRF without bearer credentials', async () => {
  const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify({ok:true})))
  vi.stubGlobal('fetch',fetcher); setCsrf('csrf-value')
  await api('/requests','POST',{budget:0})
  expect(fetcher).toHaveBeenCalledWith('/api/requests',expect.objectContaining({credentials:'same-origin',headers:{'Content-Type':'application/json','X-CSRF-Token':'csrf-value'}}))
})
it('marks timed-out writes ambiguous and never retries them', async () => {
  vi.useFakeTimers()
  const fetcher = vi.fn((_url, init: RequestInit) => new Promise((_resolve,reject) => init.signal!.addEventListener('abort',() => reject(new Error('aborted')))))
  vi.stubGlobal('fetch',fetcher)
  const result = expect(api('/requests/x/submit','POST',{version:1})).rejects.toMatchObject({ambiguous:true})
  await vi.advanceTimersByTimeAsync(120000)
  await result
  expect(fetcher).toHaveBeenCalledTimes(1)
})
it('preserves stale-version status and readable validation details', async () => {
  vi.stubGlobal('fetch',vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({detail:'Reload latest version'}),{status:409})).mockResolvedValueOnce(new Response(JSON.stringify({detail:[{loc:['body','budget'],msg:'Must be non-negative'}]}),{status:422})))
  await expect(api('/requests/x','PUT',{})).rejects.toMatchObject({status:409,ambiguous:false})
  await expect(api('/requests','POST',{})).rejects.toThrow('body.budget: Must be non-negative')
})
