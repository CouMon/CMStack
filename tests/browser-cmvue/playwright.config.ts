import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: '.',
  testMatch: '**/*.spec.ts',
  workers: 1,
  retries: 0,
  reporter: 'list',
  use: {
    channel: 'chromium',
    baseURL: process.env.CM_WEB_URL ?? 'http://127.0.0.1:8000',
    trace: 'retain-on-failure',
  },
})
