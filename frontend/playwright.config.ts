import { defineConfig } from '@playwright/test'
export default defineConfig({
  testDir: './e2e', workers: 1, timeout: 60000,
  use: { baseURL: 'http://127.0.0.1:18000', browserName: 'chromium', screenshot: 'only-on-failure' },
  outputDir: '../test-results/react-browser',
  webServer: [
    { command: 'cd .. && /home/ashwin/venvs/procureflow/bin/python -m scripts.frontend_test_server', url: 'http://127.0.0.1:18000/health', reuseExistingServer: false, timeout: 30000 },
    { command: 'PF_API_PROXY_TARGET=http://127.0.0.1:18000 npm run dev -- --port 15173 --strictPort', url: 'http://127.0.0.1:15173', reuseExistingServer: false, timeout: 30000 },
  ],
})
