import { defineConfig } from '@playwright/test'
import { fileURLToPath } from 'node:url'
const root = fileURLToPath(new URL('..', import.meta.url))
const python = process.env.PF_PYTHON || 'python'
// Quote the executable as one shell argument (including paths with spaces).
const quotedPython = process.platform === 'win32'
  ? `"${python.replaceAll('"', '""')}"`
  : `'${python.replaceAll("'", "'\\''")}'`
export default defineConfig({
  testDir: './e2e', workers: 1, timeout: 60000,
  forbidOnly: !!process.env.CI, retries: 0,
  use: { baseURL: 'http://127.0.0.1:18000', browserName: 'chromium', screenshot: 'only-on-failure' },
  outputDir: '../test-results/react-browser',
  webServer: [
    { command: `${quotedPython} -m scripts.frontend_test_server`, cwd: root,
      wait: { stderr: /Uvicorn running on/ }, timeout: 30000,
      reuseExistingServer: false, gracefulShutdown: { signal: 'SIGTERM', timeout: 5000 } },
    { command: 'npm run dev -- --port 15173 --strictPort',
      env: { PF_API_PROXY_TARGET: 'http://127.0.0.1:18000' },
      wait: { stdout: /Local:.*15173/ }, timeout: 30000,
      reuseExistingServer: false, gracefulShutdown: { signal: 'SIGTERM', timeout: 5000 } },
  ],
})
