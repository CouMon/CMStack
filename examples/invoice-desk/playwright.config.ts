import { defineConfig } from '@playwright/test'

const origin = process.env.CM_ORIGIN
if (!origin || !/^http:\/\/127\.0\.0\.1:\d+$/.test(origin) || !process.env.CM_WEB_CREDENTIALS) {
  throw new Error(
    'Set CM_ORIGIN and CM_WEB_CREDENTIALS to run against a disposable local database.',
  )
}

export default defineConfig({
  testDir: './tests/browser',
  outputDir: '../../reports/p2b-cmvue/invoice-playwright-results',
  workers: 1,
  reporter: 'list',
  use: {
    baseURL: origin,
    browserName: 'chromium',
    channel: 'chromium',
    trace: 'off',
    screenshot: 'off',
    video: 'off',
  },
})
