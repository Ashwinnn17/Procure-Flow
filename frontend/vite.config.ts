import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'
import { env } from 'node:process'
export default defineConfig({
  plugins: [react()],
  server: { proxy: { '/api': { target: env.PF_API_PROXY_TARGET || 'http://127.0.0.1:8000', changeOrigin: false } } },
  test: { environment: 'jsdom', setupFiles: './src/test-setup.ts', include: ['src/**/*.test.ts?(x)'] },
})
