import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: './tests',
  // The beta stack opens each browser's own sandbox and the local stack needs the reviewer
  // token, so each run takes only the specs written for its access. The public front page is
  // the same on both, so its vendor-bills spec runs once, on the local stack. Uploads need
  // their switch turned on, so they run on a beta stack of their own ("uploads"); units also
  // need a worker with a scripted model ("units").
  testIgnore: {
    sandbox: ['login.spec.ts', 'review.spec.ts', 'vendor-bills.spec.ts', 'uploads.spec.ts', 'units.spec.ts'],
    uploads: ['login.spec.ts', 'review.spec.ts', 'vendor-bills.spec.ts', 'beta.spec.ts', 'units.spec.ts'],
    units: ['login.spec.ts', 'review.spec.ts', 'vendor-bills.spec.ts', 'beta.spec.ts', 'uploads.spec.ts'],
  }[process.env.DOCKET_ACCESS ?? ''] ?? ['beta.spec.ts', 'uploads.spec.ts', 'units.spec.ts'],
  workers: 1,
  retries: 0,
  forbidOnly: true,
  timeout: 90_000,
  globalTimeout: 240_000,
  reporter: 'list',
  use: {
    baseURL: process.env.DOCKET_BROWSER_URL,
    headless: true,
    channel: 'chromium',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
});
