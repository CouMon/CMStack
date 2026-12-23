import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: '.',
  testMatch: 'component-contract.spec.ts',
  workers: 1,
  retries: 0,
  reporter: 'list',
  use: {
    channel: 'chromium',
    baseURL: 'http://127.0.0.1:8142',
    trace: 'retain-on-failure',
  },
  webServer: {
    command:
      'node ../../apps/reference/web/node_modules/vite/bin/vite.js --config component-contract-fixture/vite.config.mjs --host 127.0.0.1 --port 8142 --strictPort',
    url: 'http://127.0.0.1:8142',
    reuseExistingServer: false,
    timeout: 120000,
  },
})
