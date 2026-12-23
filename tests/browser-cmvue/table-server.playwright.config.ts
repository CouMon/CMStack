import { defineConfig } from '@playwright/test'
import { fileURLToPath } from 'node:url'

const workspaceRoot = fileURLToPath(new URL('../..', import.meta.url))

export default defineConfig({
  testDir: '.',
  testMatch: 'table-server.spec.ts',
  workers: 1,
  retries: 0,
  reporter: 'list',
  webServer: {
    command: 'node tests/browser-cmvue/table-fixture/dev-server.mjs',
    cwd: workspaceRoot,
    url: 'http://127.0.0.1:8125',
    timeout: 120000,
    reuseExistingServer: false,
  },
  use: {
    channel: 'chromium',
    baseURL: 'http://127.0.0.1:8125',
    trace: 'retain-on-failure',
  },
})
