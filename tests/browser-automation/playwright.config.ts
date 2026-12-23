import { defineConfig } from '@playwright/test'
import { resolve } from 'node:path'

export default defineConfig({
  testDir: '.',
  timeout: 120000,
  workers: 1,
  retries: 0,
  reporter: [
    ['list'],
    ['json', { outputFile: resolve(process.env.CM_WEB_REPORT ?? 'reports/p1b/browser-current.json') }],
  ],
  use: {
    channel: 'chromium',
    baseURL: process.env.CM_WEB_URL,
    ignoreHTTPSErrors: true,
    trace: 'retain-on-failure',
  },
})
