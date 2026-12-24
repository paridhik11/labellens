/** Real password-form verification for the advanced professional page, using local environment credentials. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { createRequire } = require('node:module');
const req = createRequire(path.join(process.env.PLAYWRIGHT_DIR || process.cwd(), 'x.js'));
const { chromium } = req('playwright');
const base = process.env.BASE || 'http://127.0.0.1:8000';
const out = process.env.OUT || '/tmp/labellens-auth-smoke';

(async () => {
  assert.ok(process.env.LABELLENS_EDITOR_USER && process.env.LABELLENS_EDITOR_PASSWORD,
    'Configure local editor credentials before running the authentication smoke check');
  fs.mkdirSync(out, { recursive: true });
  const browser = await chromium.launch({ headless: true, channel: process.env.PW_CHANNEL || 'chrome' });
  try {
    const page = await browser.newPage();
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(`${base}/ui/professional/index.html`);
    await page.locator('[data-testid="auth-dialog"]').waitFor();
    console.log('PASS anonymous advanced page requires sign-in');
    await page.locator('[data-testid="auth-user"]').fill(process.env.LABELLENS_EDITOR_USER);
    await page.locator('[data-testid="auth-password"]').fill('intentionally-wrong-password');
    await page.locator('[data-testid="auth-submit"]').click();
    await page.waitForFunction(() => document.querySelector('[data-testid="auth-error"]').textContent.includes('incorrect'));
    console.log('PASS wrong password displays an error without entering the workspace');
    await page.locator('[data-testid="auth-password"]').fill(process.env.LABELLENS_EDITOR_PASSWORD);
    await page.locator('[data-testid="auth-submit"]').click();
    await page.locator('[data-testid="auth-dialog"]').waitFor({ state: 'detached' });
    await page.waitForFunction(() => document.querySelector('#headerUserBadge').innerText.includes('editor'));
    assert.equal(await page.evaluate(() => window.LabelLensData.CONFIG.currentUserHeader), process.env.LABELLENS_EDITOR_USER);
    assert.equal(await page.locator('#demoUserSelect').count(), 0);
    console.log('PASS verified account shown with no identity selector');
    await page.screenshot({ path: path.join(out, 'advanced-signed-in.png'), fullPage: true });
    const oldCookies = await page.context().cookies();
    await page.locator('[data-testid="auth-logout"]').click();
    await page.locator('[data-testid="auth-dialog"]').waitFor();
    const context = await browser.newContext();
    await context.addCookies(oldCookies);
    const replay = await context.request.get(`${base}/me`);
    assert.equal(replay.status(), 401);
    await context.close();
    assert.deepEqual(errors, []);
    console.log('PASS sign-out returns to login and rejects the previous cookie');
    fs.writeFileSync(path.join(out, 'results.json'), JSON.stringify({ checks: 4, failed: 0, base }, null, 2));
    console.log('4 authentication checks, 0 FAIL');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error.message); process.exitCode = 1; });
