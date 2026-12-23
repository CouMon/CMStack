import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: '.',
  testMatch: 'table-query-scope.spec.mjs',
  workers: 1,
  retries: 0,
  reporter: 'list',
  outputDir: '.cmstack/table-query-scope-results',
  webServer: {
    command: 'node table-query-scope/dev-server.mjs',
    url: 'http://127.0.0.1:8138',
    timeout: 30000,
    reuseExistingServer: false,
  },
  use: { channel: 'chromium', baseURL: 'http://127.0.0.1:8138' },
})
