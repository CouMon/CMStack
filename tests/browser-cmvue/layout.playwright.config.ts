import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: '.',
  testMatch: 'layout.spec.ts',
  workers: 1,
  retries: 0,
  reporter: 'list',
  use: { channel: 'chromium', baseURL: 'http://127.0.0.1:8136', trace: 'retain-on-failure' },
  webServer: {
    command:
      'node ../../apps/reference/web/node_modules/vite/bin/vite.js --config layout-fixture/vite.config.mjs --host 127.0.0.1 --port 8136 --strictPort',
    url: 'http://127.0.0.1:8136',
    reuseExistingServer: !process.env.CI,
  },
})
