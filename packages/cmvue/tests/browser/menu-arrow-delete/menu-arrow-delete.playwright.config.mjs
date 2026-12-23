import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: '.',
  testMatch: 'menu-arrow-delete.spec.mjs',
  workers: 1,
  retries: 0,
  reporter: 'list',
  outputDir: '../../../.cmstack/menu-arrow-delete-results',
  webServer: {
    command: 'node dev-server.mjs',
    url: 'http://127.0.0.1:8139',
    timeout: 30000,
    reuseExistingServer: false,
  },
  use: { channel: 'chromium', baseURL: 'http://127.0.0.1:8139' },
})