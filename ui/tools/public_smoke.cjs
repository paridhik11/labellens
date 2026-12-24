const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { createRequire } = require('node:module');
const req = createRequire(path.join(process.env.PLAYWRIGHT_DIR || process.cwd(), 'check.js'));
const { chromium } = req('playwright');
const base = (process.env.BASE || 'http://127.0.0.1:8000').replace(/\/$/, '');
const out = process.env.OUT || path.join(require('node:os').tmpdir(), 'labellens-public-validation');
const root = path.resolve(__dirname, '..', '..');
fs.mkdirSync(out, { recursive: true });

(async () => {
  const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || undefined, headless: true });
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  const errors = [];
  const mocks = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('response', r => { if (r.headers()['x-mock'] === 'true') mocks.push(r.url()); });
  try {
    await page.goto(base + '/ui/public/index.html');
    const [chooser] = await Promise.all([
      page.waitForEvent('filechooser'), page.locator('[data-testid="upload-photo"]').click(),
    ]);
    await chooser.setFiles(path.join(root, 'demo_photos/public/04_barcode_aspirin.jpg'));
    const panel = page.locator('[data-testid="scan-confirm-panel"]');
    await panel.waitFor({ timeout: 90000 });
    assert.match(await panel.innerText(), /Aspirin/i);
    console.log('PASS real photo scan proposes Aspirin');
    assert.equal(await page.locator('#btnP2AskTeaser').count(), 0);
    console.log('PASS reference information stays hidden before confirmation');
    await page.screenshot({ path: path.join(out, 'before-confirmation.png'), fullPage: true });
    await page.locator('[data-testid="scan-confirm"]').click();
    await page.locator('#btnP2AskTeaser').waitFor({ timeout: 60000 });
    assert.match(await page.locator('#publicDynamicContent').innerText(), /Aspirin/i);
    console.log('PASS explicit confirmation displays the reference label');
    await page.screenshot({ path: path.join(out, 'confirmed-label.png'), fullPage: true });
    await page.locator('#btnP2AskTeaser').click();
    await page.locator('#p3QuestionInput').fill('what are the warnings');
    await page.locator('#btnP3AskSubmit').click();
    await page.locator('[data-testid="citation"]').first().waitFor({ timeout: 60000 });
    assert.ok(await page.locator('[data-testid="citation"]').count() > 0);
    assert.deepEqual(errors, []);
    assert.deepEqual(mocks, []);
    await page.screenshot({ path: path.join(out, 'cited-answer.png'), fullPage: true });
    console.log('PASS warnings show cited label passages, with no page errors or mock responses');
    fs.writeFileSync(path.join(out, 'results.json'), JSON.stringify({
      base, photo: 'demo_photos/public/04_barcode_aspirin.jpg', checks: 4, failed: 0,
      source: 'DailyMed artwork with simulated camera conditions, not a phone photo',
    }, null, 2));
    console.log('4 checks, 0 FAIL');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
/**
 * Real public UI smoke check: photo match, explicit confirmation, then cited label passages.
 * The demo image is DailyMed artwork with simulated camera conditions, not a real phone photo.
 * PLAYWRIGHT_DIR=<folder with node_modules> PW_CHANNEL=chrome node ui/tools/public_smoke.cjs
 * BASE and OUT select the running demo and evidence directory. No response is mocked.
 */
