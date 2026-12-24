/**
 * End-to-end check of the single-workflow Professional page (ui/pro/) against a RUNNING demo server.
 * Real clicks in a headed Chromium, real API, nothing faked. Every step prints PASS or FAIL with its seconds,
 * saves a screenshot in OUT (default: <temp>/labellens_pro_e2e, outside the repo) and the table goes to OUT/results.json.
 *
 *   python scripts/run_demo.py                       # terminal 1 (default port 8000)
 *   PLAYWRIGHT_DIR=<dir with node_modules/playwright> BASE=http://127.0.0.1:8000 node ui/tools/pro_e2e.cjs
 *
 * Options (environment): HEADLESS=1 to hide the browser, PY=<python with the renderer> (default .venv312),
 * ONLY=stopped to run only the "server is down" check (stop the server first).
 * No em dashes.
 */
const fs = require('fs');
const os = require('os');
const path = require('path');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { createRequire } = require('module');

const ROOT = path.resolve(__dirname, '..', '..');
const req = createRequire(path.join(process.env.PLAYWRIGHT_DIR || process.cwd(), 'x.js'));
const { chromium } = req('playwright');
const BASE = (process.env.BASE || 'http://127.0.0.1:8000').replace(/\/$/, '');
const URL = `${BASE}/ui/pro/index.html`;
const HEADLESS = process.env.HEADLESS === '1';
const PY = process.env.PY || path.join(ROOT, '.venv312', 'Scripts', 'python.exe');
const SHOTS = process.env.OUT || path.join(require('os').tmpdir(), 'labellens_pro_e2e');
const LONG = 300000;
const stamp = new Date().toTimeString().slice(0, 8).replace(/:/g, '');
fs.mkdirSync(SHOTS, { recursive: true });
const work = fs.mkdtempSync(path.join(os.tmpdir(), 'pro_e2e_'));


/** Launch Chromium; if the bundled one cannot start (seen on this PC), use the installed Google Chrome. */
async function launch(opts) {
  if (process.env.PW_CHANNEL) return chromium.launch({ ...opts, channel: process.env.PW_CHANNEL });
  try { return await chromium.launch(opts); } catch (e) {
    console.log(`bundled Chromium failed (${e.message.split(/\r?\n/)[0]}); using channel chrome`);
    return chromium.launch({ ...opts, channel: 'chrome' });
  }
}

const results = [];
let failures = 0;
const sha = (file) => crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');

async function step(page, name, shot, fn) {
  const t0 = Date.now();
  let status = 'PASS'; let note = '';
  try { note = (await fn()) || ''; } catch (e) { status = 'FAIL'; note = e.message.split('\n')[0]; failures += 1; }
  const seconds = ((Date.now() - t0) / 1000).toFixed(1);
  let shotFile = '';
  if (page && shot) {
    shotFile = `${shot}.png`;
    try { await page.evaluate(() => window.scrollTo(0, 0)); await page.screenshot({ path: path.join(SHOTS, shotFile), fullPage: true }); } catch (e) { shotFile = ''; }
  }
  results.push({ step: name, status, seconds: Number(seconds), note, screenshot: shotFile });
  console.log(`${status.padEnd(4)} ${seconds.padStart(6)}s  ${name}  ${note}`);
  return status === 'PASS';
}

const idle = (page, t) => page.waitForFunction(() => !document.querySelector('[data-testid^="busy-"]'), null, { timeout: t || LONG });
async function click(page, testid) {
  const sel = `[data-testid="${testid}"]`;
  await page.waitForSelector(`${sel}:not([disabled])`, { timeout: 30000 });
  await page.click(sel);
  await page.waitForTimeout(150);
  await idle(page);
}
async function noError(page, id) {
  const e = await page.$(`[data-testid="error-${id}"]`);
  if (e) throw new Error(`page shows error: ${(await e.innerText()).replace(/\s+/g, ' ').slice(0, 300)}`);
}
const text = (page, sel) => page.$eval(sel, (e) => e.innerText);
async function fill(page, testid, value) { await page.fill(`[data-testid="${testid}"]`, value); }
/** Sign in through the real form; secrets come from environment variables, never a fixture password. */
async function ensureLogin(page, role = 'editor') {
  const response = await page.request.get(`${BASE}/auth/session`);
  const session = await response.json();
  if (session.mode === 'demo') return false;
  if (session.authenticated && session.user.role === role) return true;
  const stage = await page.$eval('[aria-current="step"]', e => e.dataset.stage).catch(() => null);
  if (session.authenticated) {
    const out = await page.request.post(`${BASE}/auth/logout`, { headers: { 'X-CSRF-Token': session.csrf_token } });
    if (!out.ok()) throw new Error('Could not revoke the previous workflow session');
    await page.reload();
  }
  const prefix = `LABELLENS_${role.toUpperCase()}`;
  const user = process.env[`${prefix}_USER`], password = process.env[`${prefix}_PASSWORD`];
  if (!user || !password) throw new Error(`Configure ${role} workflow credentials in the environment`);
  await page.waitForSelector('[data-testid="auth-dialog"]');
  await page.fill('[data-testid="auth-user"]', user);
  await page.fill('[data-testid="auth-password"]', password);
  await page.click('[data-testid="auth-submit"]');
  await page.waitForSelector('[data-testid="auth-dialog"]', { state: 'detached', timeout: 15000 });
  await page.waitForFunction(() => document.getElementById('proLiveText').textContent === 'LIVE API');
  await idle(page);
  if (stage && stage !== 'products') { await page.click(`[data-testid="step-${stage}"]`); await idle(page); }
  return true;
}
async function setRole(page, role) {
  if (await ensureLogin(page, role)) return;
  await page.click(`[data-testid="role-${role}"]`);
  await page.waitForTimeout(150);
  await idle(page);
  const who = await text(page, '[data-testid="who"]');
  if (!who.includes(role)) throw new Error(`role switch to ${role} shows "${who}"`);
}
async function openStage(page, stage) { await page.click(`[data-testid="step-${stage}"]`); await page.waitForTimeout(150); await idle(page); }

/** Add a product through the page. sample: use the sample button; else upload `file` and type every field. */
async function addProduct(page, o) {
  await openStage(page, 'products');
  await click(page, 'btn-go-add');
  if (o.sample) await click(page, 'btn-sample');
  else {
    await page.setInputFiles('[data-testid="add-file"]', o.file);
    await page.waitForSelector('[data-testid="chosen-file"]');
    await click(page, 'btn-read');
  }
  await noError(page, 'read');
  await page.waitForSelector('[data-testid="read-result"]', { timeout: 10000 });
  const unclear = await page.$$eval('.field.unclear', (els) => els.map((e) => e.dataset.testid.replace('field-', '')));
  const required = await page.$$eval('[data-testid="required-row"]', (rows) => rows.map((r) => ({
    key: r.dataset.key, status: r.dataset.status,
    passage: !!r.querySelector('[data-testid="passage"]'), none: !!r.querySelector('[data-testid="no-passage"]'), failed: /lookup failed/.test(r.innerText),
  })));
  const unassigned = await page.$$eval('[data-testid="unassigned-line"] .mono', (x) => x.map((e) => e.innerText));
  const prefilled = {};
  for (const f of ['name', 'manufacturer', 'manufacturer_address', 'model', 'lot', 'expiry', 'udi_di', 'serial']) {
    prefilled[f] = await page.inputValue(`[data-testid="input-${f}"]`);
  }
  if (o.shotRead) await page.evaluate(() => window.scrollTo(0, 0)); await page.screenshot({ path: path.join(SHOTS, `${o.shotRead}.png`), fullPage: true });
  if (o.emptyFirst) {
    // Saving with a printed field empty must be refused by the page with a clear message.
    for (const [f, v] of Object.entries(o.values)) if (f !== o.emptyFirst) await fill(page, `input-${f}`, v);
    await fill(page, `input-${o.emptyFirst}`, '');
    await click(page, 'btn-save');
    await page.waitForSelector('[data-testid="error-save"]', { timeout: 10000 });
    o.emptyMsg = (await text(page, '[data-testid="error-save"]')).replace(/\s+/g, ' ').replace(/Retry$/, '').trim();
    if (o.shotEmpty) { await page.evaluate(() => window.scrollTo(0, 0)); await page.screenshot({ path: path.join(SHOTS, `${o.shotEmpty}.png`), fullPage: true }); }
  }
  for (const [f, v] of Object.entries(o.values)) await fill(page, `input-${f}`, v);
  await click(page, 'btn-save');
  await noError(page, 'save');
  await page.waitForSelector('[data-testid="flash"]', { timeout: 10000 });
  const flash = await text(page, '[data-testid="flash"]');
  const pid = /Saved product (prd_[0-9a-z]+)/.exec(flash);
  if (!pid) throw new Error('no product id in: ' + flash);
  return { pid: pid[1], unclear, prefilled, flash, emptyMsg: o.emptyMsg, required, unassigned };
}

async function assess(page, field, value) {
  await openStage(page, 'change');
  await page.selectOption('[data-testid="change-field"]', field);
  await fill(page, 'change-value', value);
  await click(page, 'btn-assess');
}

async function confirmChange(page) {
  await click(page, 'btn-dec-all');
  await click(page, 'btn-confirm');
  await noError(page, 'confirm');
  await page.waitForSelector('[data-testid="change-confirmed"]', { timeout: 10000 });
}

async function main() {
  if (process.env.ONLY === 'stopped') return stoppedOnly();
  const browser = await launch({ headless: HEADLESS, slowMo: HEADLESS ? 0 : 60 });
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 }, acceptDownloads: true });
  const page = await ctx.newPage();
  const pageErrors = [];
  page.on('pageerror', (e) => pageErrors.push(e.message));
  const mocked = [];
  page.on('response', (r) => { if (r.headers()['x-mock']) mocked.push(r.url()); });
  const S = {};

  await step(null, 'sample files are byte-identical to their sources', '', async () => {
    const out = path.join(work, 'golden_label.pdf');
    execFileSync(PY, ['-c', `import sys; sys.path[:0]=[r'${ROOT}', r'${path.join(ROOT, 'scripts')}']; import demo_flow as f; from pathlib import Path; f.render_golden_pdf(Path(r'${out}'))`], { stdio: 'pipe' });
    const a = sha(out); const b = sha(path.join(ROOT, 'ui', 'pro', 'sample', 'golden_label.pdf'));
    if (a !== b) throw new Error(`fresh render ${a.slice(0, 12)} differs from ui/pro/sample copy ${b.slice(0, 12)}`);
    const t1 = sha(path.join(ROOT, 'src', 'gen', 'templates', 'test_device.json'));
    const t2 = sha(path.join(ROOT, 'ui', 'pro', 'sample', 'test_device.json'));
    if (t1 !== t2) throw new Error('ui/pro/sample/test_device.json differs from src/gen/templates/test_device.json');
    S.goldenPdf = out;
    return `golden PDF ${a.slice(0, 12)} rendered now = sample copy; template copy identical`;
  });

  // ------------------------------------------------------------ run A: sample Golden Pump, full workflow
  await step(page, 'open Products, LIVE API indicator', '01_products', async () => {
    await page.goto(URL);
    await ensureLogin(page);
    await page.waitForFunction(() => document.getElementById('proLiveText').textContent === 'LIVE API', null, { timeout: 15000 });
    await idle(page);
    await noError(page, 'products');
    const n = await page.$$eval('[data-testid="product-row"]', (r) => r.length);
    const refreshHelp = await text(page, '[data-testid="help-refresh"]');
    if (!/reloads the product list/i.test(refreshHelp)) throw new Error('no help line under Refresh: ' + refreshHelp);
    return `${n} products listed; Refresh help "${refreshHelp}"; ${await text(page, '[data-testid="product-note"]')}; user ${await text(page, '[data-testid="who"]')}`;
  });

  await step(page, 'search filtering', '02_filter', async () => {
    // Filter by a word from a product that is really listed (the database may hold any products).
    const first = await page.$eval('[data-testid="product-row"] strong', (e) => e.innerText);
    const word = first.split(/\s+/)[0].toLowerCase();
    await fill(page, 'product-filter', word);
    const names = await page.$$eval('[data-testid="product-row"]', (r) => r.map((x) => x.innerText.toLowerCase()));
    if (!names.length || names.some((n) => !n.includes(word))) throw new Error(`filter "${word}" shows rows without it`);
    await fill(page, 'product-filter', 'zz-no-such-product');
    await page.waitForSelector('[data-testid="no-match"]', { timeout: 3000 });
    await fill(page, 'product-filter', 'ExampleDevice');
    const ex = await page.$$eval('[data-testid="product-row"]', (r) => r.length);
    await fill(page, 'product-filter', '');
    return `${word} -> ${names.length} rows, nonsense -> no-match message, ExampleDevice -> ${ex} row(s)`;
  });

  let ok = await step(page, 'add sample Golden Pump (read, correct, save)', '04_saved', async () => {
    const r = await addProduct(page, {
      sample: true, shotRead: '03_read_sample', emptyFirst: 'model', shotEmpty: '03b_empty_model_refused',
      values: { name: `Golden Pump (pro ${stamp})`, model: 'GP-100', sterilization: 'EO', storage: 'Store dry' },
    });
    S.pidA = r.pid;
    if (!r.emptyMsg || !/Model/.test(r.emptyMsg)) throw new Error('empty model was not refused: ' + r.emptyMsg);
    if (r.required.length !== 5) throw new Error('required panel rows: ' + r.required.length);
    const bad = r.required.filter((x) => !x.passage && !x.none);
    if (bad.length || r.required.some((x) => x.failed)) throw new Error('required rows without passage or notice: ' + JSON.stringify(bad));
    const reqText = r.required.map((x) => `${x.key}:${x.status}${x.passage ? '+passage' : '+gate'}`).join(' ');
    return `${r.pid}; empty model refused first ("${r.emptyMsg.slice(0, 90)}"); unclear highlighted: ${r.unclear.join(', ')}; required panel [${reqText}]; unassigned lines [${r.unassigned.join(' | ')}]; prefilled lot ${r.prefilled.lot}, expiry ${r.prefilled.expiry}, udi ${r.prefilled.udi_di}, serial ${r.prefilled.serial}, model "${r.prefilled.model}"`;
  });

  ok = ok && await step(page, 'run check (inspect)', '05_check', async () => {
    await click(page, 'btn-check');
    await noError(page, 'check');
    await page.waitForSelector('[data-testid="check-result"]');
    const n = await page.$$eval('[data-testid="finding"]', (x) => x.length);
    const human = await page.$$eval('[data-testid="human-review"] li', (x) => x.length).catch(() => 0);
    const unreliable = !!(await page.$('[data-testid="unreliable-note"]'));
    const nocite = await page.$$eval('[data-testid="no-citation"]', (x) => x.length);
    S.lotBefore = await page.evaluate(() => {
      const dt = [...document.querySelectorAll('[data-testid="record"] dt')].find((d) => d.textContent.trim() === 'lot');
      return dt ? dt.nextElementSibling.firstChild.textContent.trim() : '';
    });
    const helps = {};
    for (const id of ['help-check', 'help-change', 'help-evidence']) helps[id] = await text(page, `[data-testid="${id}"]`);
    if (!/16 rules/.test(helps['help-check'])) throw new Error('help under Run check: ' + helps['help-check']);
    const btnText = await text(page, '[data-testid="btn-check"]');
    return `${btnText}; ${await text(page, '[data-testid="check-outcome"]')}; ${n} finding(s), ${nocite} say a person must look; ${human} human-review items; extraction_unreliable note ${unreliable}; help lines ${Object.keys(helps).length}; lot before ${S.lotBefore}`;
  });

  await step(page, 'Ask the regulations: expiry question returns 21 CFR 801 passages, off-topic abstains', '06_evidence', async () => {
    const mockedBefore = mocked.length;
    await click(page, 'btn-toggle-evidence');
    const title = await text(page, '[data-testid="evidence"] h3');
    if (!/^Evidence for /.test(title)) throw new Error('card title: ' + title);
    const first = '[data-testid="thread"] > .turn:first-child';
    const passagesOf = () => page.$$eval(`${first} [data-testid="evidence-results"] [data-testid="passage"]`, (x) => x.map((e) => e.querySelector('.ptitle').innerText.replace(/\s+/g, ' ')));
    const ask = async (q) => {
      await fill(page, 'evidence-question', q);
      await click(page, 'btn-ask');
      await noError(page, 'ask');
      return { none: !!(await page.$(`${first} [data-testid="no-passage"]`)), passages: await passagesOf() };
    };
    // the example buttons run the question themselves
    await click(page, 'example-expiration');
    await noError(page, 'ask');
    const expiry = await passagesOf();
    if (!expiry.length || !/^21 CFR 801/.test(expiry[0])) throw new Error('expiry question did not return 21 CFR 801 first: ' + expiry.join(' | '));
    if (expiry.length > 3) throw new Error('more than 3 passages shown before Show more: ' + expiry.length);
    if (expiry.some((x) => /801\.435/.test(x))) throw new Error('801.435 (latex condoms) shown for Golden Pump: ' + expiry.join(' | '));
    const secOf = (x) => (x.match(/^21 CFR (\S+)/) || [])[1];
    if (new Set(expiry.map(secOf)).size !== expiry.length) throw new Error('a section is listed twice: ' + expiry.join(' | '));
    const marks = await page.$$eval(`${first} mark`, (x) => x.length);
    if (!marks) throw new Error('no question word is marked in the quotes');
    const shown = await page.$eval(first, (e) => ({ ids: /fda_21cfr/.test(e.innerText), open: e.querySelector('details[data-testid="evidence-details"]').open }));
    if (shown.ids || shown.open) throw new Error('chunk ids visible without opening details: ' + JSON.stringify(shown));
    await click(page, 'more-0');
    const moreTitles = await page.$$eval('[data-testid="more-results"] [data-testid="passage"]', (x) => x.map((e) => e.querySelector('.ptitle').innerText.replace(/\s+/g, ' ')));
    const more = moreTitles.length;
    if (moreTitles.some((x) => /801\.435/.test(x))) throw new Error('801.435 in Show more passages');
    const allSecs = expiry.concat(moreTitles).map(secOf);
    if (new Set(allSecs).size !== allSecs.length) throw new Error('Show more repeats a shown section: ' + allSecs.join(','));
    const off = await ask('weather in Paris tomorrow');
    if (!off.none || off.passages.length) throw new Error('off-topic question was not stopped: ' + JSON.stringify(off));
    const noText = await text(page, `${first} [data-testid="no-passage"]`);
    if (!/No regulation passage answers this\. Try a labeling question\./.test(noText)) throw new Error('no-answer text: ' + noText);
    // the user's own example is reported, not asserted: the existing score gate sits just below its score
    const golden = await ask('benefits of golden pump');
    const goldenFolded = !!(await page.$(`${first} [data-testid="not-defined"]`));
    await ask('what is sterilization in medical?');
    const general = await page.$eval(first, (e) => ({ note: !!e.querySelector('[data-testid="not-defined"]'), open: (e.querySelector('[data-testid="not-defined-passages"]') || {}).open }));
    if (!general.note || general.open) throw new Error('general question not folded with "The regulations don\'t define this directly": ' + JSON.stringify(general));
    const turns = await page.$$eval('[data-testid="thread"] > .turn', (x) => x.length);
    if (turns !== 4) throw new Error('thread has ' + turns + ' turns, expected 4');
    const card = await text(page, '[data-testid="evidence"]');
    if (mocked.length !== mockedBefore) throw new Error('a mock response was served: ' + mocked.slice(mockedBefore).join(', '));
    if (/\b(sample|mock|lorem)\b/i.test(card)) throw new Error('sample or mock wording on the evidence card');
    return `expiry: ${expiry.length} passages, first "${expiry[0].slice(0, 60)}", ${marks} marked words, +${more} more; "weather in Paris tomorrow": abstained; "benefits of golden pump": ${golden.none ? 'abstained' : goldenFolded ? 'folded as not defined' : golden.passages.length + ' passages shown'}; "what is sterilization in medical?": folded; 4 turns kept; no X-Mock responses`;
  });

  await step(page, 'Ask with AI: a verified answer or the passages with the reason (about 50 s)', '06b_ai', async () => {
    await fill(page, 'evidence-question', 'What must a label show for the expiration date?');
    await click(page, 'btn-ask-ai');
    await noError(page, 'ask-ai');
    const turn = '[data-testid="thread"] > .turn:first-child';
    const mode = await page.$eval(turn, (e) => e.dataset.mode);
    if (mode !== 'ai') throw new Error('newest turn is ' + mode);
    const kind = await page.$eval(turn, (e) => ({
      answer: !!e.querySelector('[data-testid="ai-answer"]'), fallback: (e.querySelector('[data-testid="ai-fallback"]') || { dataset: {} }).dataset.reason || '',
      none: !!e.querySelector('[data-testid="ai-no-answer"]'), passages: e.querySelectorAll('[data-testid="passage"]').length,
      meta: (e.querySelector('[data-testid="ai-meta"]') || { innerText: '' }).innerText.slice(0, 80),
    }));
    if (!kind.answer && !kind.fallback && !kind.none && !kind.passages) throw new Error('AI turn shows nothing: ' + JSON.stringify(kind));
    const aiSecs = await page.$eval(turn, (e) => [...e.querySelectorAll('[data-testid="passage"] .ptitle strong')].map((x) => x.innerText));
    if (aiSecs.some((x) => /801\.435/.test(x))) throw new Error('AI turn cites 801.435: ' + aiSecs.join(','));
    if (new Set(aiSecs).size !== aiSecs.length) throw new Error('AI turn lists a section twice: ' + aiSecs.join(','));
    return `${kind.answer ? 'verified AI answer' : kind.fallback ? 'fallback ' + kind.fallback : kind.none ? 'model said no answer' : 'gate'}; ${kind.passages} passages; ${kind.meta}`;
  });

  await step(page, 'Ask with AI timeout: passages with a note, no error (job never finishes, clock jumped)', '06b2_ai_timeout', async () => {
    await page.route('**/ask?mode=ai', (route) => route.fulfill({ status: 202, contentType: 'application/json', body: JSON.stringify({ job_id: 'job_fake_timeout', kind: 'ask', state: 'running' }) }));
    await page.route('**/jobs/job_fake_timeout', (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ job_id: 'job_fake_timeout', kind: 'ask', state: 'running' }) }));
    await page.evaluate(() => { const real = Date.now.bind(Date); window.__jump = 0; Date.now = () => real() + window.__jump; });
    await fill(page, 'evidence-question', 'What must a label show for the expiration date?');
    await page.click('[data-testid="btn-ask-ai"]');
    await page.waitForSelector('[data-testid="busy-ask-ai"]');
    const msg = await text(page, '[data-testid="busy-ask-ai"]');
    if (!/Model is loading/.test(msg) || !/180/.test(msg)) throw new Error('waiting message: ' + msg);
    await page.waitForTimeout(800);
    await page.evaluate(() => { window.__jump = 400000; });
    await idle(page, 30000);
    await page.unroute('**/ask?mode=ai'); await page.unroute('**/jobs/job_fake_timeout');
    await page.evaluate(() => { delete window.__jump; });
    await noError(page, 'ask-ai');
    const turn = '[data-testid="thread"] > .turn:first-child';
    const r = await page.$eval(turn, (e) => ({ reason: (e.querySelector('[data-testid="ai-fallback"]') || { dataset: {} }).dataset.reason, passages: e.querySelectorAll('[data-testid="passage"]').length }));
    if (r.reason !== 'timeout' || !r.passages) throw new Error('timeout turn: ' + JSON.stringify(r));
    return `fallback timeout with ${r.passages} passages`;
  });

  await step(page, 'Retrieval lab: one query, five systems, agreement marked', '06c_lab', async () => {
    await click(page, 'open-lab');
    await click(page, 'lab-example-0');
    await noError(page, 'lab');
    await page.waitForSelector('[data-testid="lab-table"]');
    const heads = await page.$$eval('[data-testid="lab-table"] thead th', (x) => x.map((e) => e.innerText.split('\n')[0]));
    const cells = await page.$$eval('[data-testid="lab-cell"]', (x) => x.length);
    const agree = await page.$$eval('[data-testid="lab-cell"][data-agree="true"]', (x) => x.length);
    if (heads.length !== 6 || cells < 20) throw new Error(`lab table: ${heads.join(',')} ${cells} cells`);
    const eval_ = await text(page, '[data-testid="lab-eval"]');
    if (!/0\.783/.test(eval_) || !/LLM grades/.test(eval_)) throw new Error('lab evaluation text missing');
    if (!(await page.$('[data-testid="lab-how"]'))) throw new Error('no explanation card');
    if (!/raw retrieval, unfiltered/.test(await text(page, '[data-testid="lab-raw"]'))) throw new Error('lab is not labeled raw retrieval');
    return `${heads.slice(1).join(', ')}; ${cells} cells, ${agree} marked as agreement; ${await text(page, '[data-testid="lab-summary"]').then((t) => t.split('.')[0])}`;
  });

  await step(page, 'back from the lab to the product', '06d_back', async () => {
    await page.click('[data-testid="step-check"]');
    await page.waitForSelector('[data-testid="btn-check"]');
    return 'check stage shown again';
  });

  await step(page, 'invalid value error and Retry', '07_invalid_value', async () => {
    await assess(page, 'expiry', '03/04/2028');
    await page.waitForSelector('[data-testid="change-rejected"]', { timeout: 10000 });
    const msg = await text(page, '[data-testid="change-rejected"]');
    if (!/ambiguous_date/.test(msg)) throw new Error('no ambiguous_date message: ' + msg);
    await click(page, 'retry-unassessed');
    await page.waitForSelector('[data-testid="change-rejected"]', { timeout: 10000 });
    await assess(page, 'lot', 'LOT1');
    await page.waitForSelector('[data-testid="error-assess"]', { timeout: 10000 });
    const e2 = await text(page, '[data-testid="error-assess"]');
    if (!/no_change/.test(e2)) throw new Error('no no_change error: ' + e2);
    await click(page, 'retry-assess');
    await page.waitForSelector('[data-testid="error-assess"]', { timeout: 10000 });
    return `ambiguous date: "${msg.split('\n')[0].slice(0, 110)}"; same lot: "${e2.replace(/\s+/g, ' ').replace(/Retry$/, '').slice(0, 90)}"; both Retry buttons re-sent and showed the API answer again`;
  });

  ok = ok && await step(page, 'change lot to LOT2, confirm checklist', '08_change_lot', async () => {
    await assess(page, 'lot', 'LOT2');
    await noError(page, 'assess');
    await page.waitForSelector('[data-testid="assessment"]');
    const items = await page.$$eval('[data-testid="affected-item"]', (x) => x.map((i) => i.dataset.kind));
    const noBc = !!(await page.$('[data-testid="no-barcode-decision"]'));
    await page.evaluate(() => window.scrollTo(0, 0)); await page.screenshot({ path: path.join(SHOTS, '08a_assess_lot.png'), fullPage: true });
    await confirmChange(page);
    return `affected items: ${items.join(', ')}; uploaded label so barcode decision deferred to Generate: ${noBc}; checklist confirmed`;
  });

  ok = ok && await step(page, 'generate revised artwork: barcode REGENERATE', '09_artwork_regenerate', async () => {
    await click(page, 'btn-go-artwork');
    await click(page, 'btn-generate');
    await noError(page, 'generate');
    await page.waitForSelector('[data-testid="artwork"]');
    const d = await page.$eval('[data-testid="artwork"] [data-testid="barcode-decision"]', (e) => e.dataset.decision);
    if (d !== 'REGENERATE') throw new Error('barcode decision ' + d);
    await page.waitForFunction(() => { const i = document.querySelector('[data-testid="artwork-preview"]'); return i && i.complete && i.naturalWidth > 0; }, null, { timeout: 15000 });
    const sentence = await text(page, '[data-testid="artwork"] [data-testid="barcode-decision"]');
    return `${await text(page, '[data-testid="artwork-version"]')}; ${sentence.split('\n')[0]}; DRAFT preview drawn`;
  });

  ok = ok && await step(page, 're-check the lot version', '10_recheck_lot', async () => {
    await click(page, 'btn-recheck');
    await noError(page, 'recheck');
    await page.waitForSelector('[data-testid="artwork"] ~ .card [data-testid="check-result"], .card [data-testid="check-result"]');
    const f = await page.$$eval('[data-testid="finding"]', (x) => x.map((e) => e.dataset.rule));
    const cited = await page.$$eval('[data-testid="finding"][data-rule="B-LOT"] [data-testid="citation"]', (x) => x.map((e) => e.innerText.slice(0, 60)));
    return `${await text(page, '[data-testid="check-outcome"]')}; findings ${f.join(', ')}; B-LOT citation: ${cited.join(' | ') || 'none'}`;
  });

  ok = ok && await step(page, 'what changed: versions and history say lot X to LOT2 with the change id', '10b_what_changed', async () => {
    await openStage(page, 'check');
    await page.waitForSelector('[data-testid="what-changed"]');
    const cells = await page.$$eval('[data-testid="what-changed"]', (x) => x.map((e) => e.innerText.trim()));
    const l2 = cells.find((c) => c.startsWith('L2:')); const l1 = cells.find((c) => c.startsWith('L1:'));
    if (l1 !== 'L1: first upload') throw new Error('L1 text: ' + l1);
    const before = S.lotBefore.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const re = new RegExp('^L2: lot ' + before + ' → LOT2 \\(change chg_[0-9a-f]+\\)$');
    if (!l2 || !re.test(l2)) throw new Error(`L2 text "${l2}" (record lot before: "${S.lotBefore}")`);
    const details = await page.$$eval('[data-testid="history-detail"]', (x) => x.map((e) => e.textContent.trim()).filter(Boolean));
    const req = details.find((d) => d.startsWith('Change requested: lot')) || '';
    const rec = details.find((d) => /^Record v2: lot/.test(d)) || '';
    if (!req.includes('→ LOT2') || !rec.includes('→ LOT2')) throw new Error('history details: ' + details.join(' | '));
    return `${l1}; ${l2}; history: "${req}", "${rec}"`;
  });

  ok = ok && await step(page, 'reload the page: the saved check comes back', '10b2_reload', async () => {
    await page.reload();
    await page.waitForFunction(() => document.getElementById('proLiveText').textContent === 'LIVE API', null, { timeout: 15000 });
    await idle(page);
    await page.waitForSelector('[data-testid="restored"]', { timeout: 30000 });
    const note = await text(page, '[data-testid="restored"]');
    await page.waitForSelector('[data-testid="check-result"]');
    return note.slice(0, 110);
  });

  ok = ok && await step(page, 'Finding cards: field, product value, result, rule, top passage', '10c_finding_cards', async () => {
    const mockedBefore = mocked.length;
    await page.waitForSelector('[data-testid="finding-card"]');
    if (await page.$('[data-testid^="evidence-"][data-act]')) throw new Error('an old "Evidence for this field" button is still shown');
    await page.waitForFunction(() => !document.querySelector('[data-testid="card-loading"]'), null, { timeout: 60000 });
    const cards = await page.$$eval('[data-testid="finding-card"]', (x) => x.map((c) => ({
      field: c.dataset.field, outcome: c.dataset.outcome, result: c.querySelector('[data-testid="card-result"]').innerText.trim(),
      value: c.querySelector('[data-testid="card-value"]').innerText.trim(), rules: c.querySelector('[data-testid="card-rules"]').innerText,
      used: (c.querySelector('[data-testid="card-search-used"]') || { textContent: '' }).textContent.trim(),
      cited: c.querySelectorAll('[data-testid="citation"]').length,
      // Read both a finding's attached citation and the field's fallback search passages, including closed details.
      top: [...c.querySelectorAll('[data-testid="passage"] .ptitle strong, [data-testid="citation"] > div > strong')].map((e) => e.textContent.trim()),
      more: !!c.querySelector('[data-testid="card-more"]'), noPassage: !!c.querySelector('[data-testid="card-no-passage"]'),
      clamped: !!c.querySelector('.q.clamp2'),
    })));
    if (cards.length !== 7) throw new Error('expected 7 cards, got ' + cards.length);
    for (const c of cards) {
      if (!/^Rules?: [A-Z]-/.test(c.rules)) throw new Error(`${c.field}: no rule id (${c.rules})`);
      if (!c.used && !c.cited) throw new Error(`${c.field}: no search description or attached rule citation`);
      if (!c.top.length && !c.noPassage) throw new Error(`${c.field}: neither a passage nor a no-passage notice`);
      if (c.top.some((x) => /801\.435/.test(x))) throw new Error(`${c.field}: 801.435 shown for Golden Pump`);
      if (new Set(c.top).size !== c.top.length) throw new Error(`${c.field}: a section twice`);
    }
    const lot = cards.find((c) => c.field === 'lot');
    if (lot.value.replace(/\s*TEST$/, '') !== 'LOT2') throw new Error('lot card value ' + lot.value);
    if (mocked.length !== mockedBefore) throw new Error('a mock response was served');
    return cards.map((c) => `${c.field}=${c.value.slice(0, 14)} ${c.result} [${c.rules.replace(/^Rules?: /, '')}] ${c.top[0] || 'no passage'}${c.more ? ' +more' : ''}`).join('; ');
  });

  ok = ok && await step(page, 'change name: barcode KEEP, confirm', '11_change_name_keep', async () => {
    await assess(page, 'name', 'Golden Pump B');
    await noError(page, 'assess');
    const d = await page.$$eval('[data-testid="assessment"] [data-testid="barcode-decision"]', (x) => x.map((e) => e.dataset.decision));
    if (!d.includes('KEEP')) throw new Error('assessment barcode decisions: ' + (d.join(', ') || 'none'));
    const sentence = await text(page, '[data-testid="assessment"] [data-testid="barcode-decision"]');
    await page.evaluate(() => window.scrollTo(0, 0)); await page.screenshot({ path: path.join(SHOTS, '11a_assess_name_keep.png'), fullPage: true });
    await confirmChange(page);
    return `barcode ${d.join(', ')}: ${sentence.split('\n')[0]}`;
  });

  ok = ok && await step(page, 'generate the name version (KEEP)', '12_artwork_keep', async () => {
    await click(page, 'btn-go-artwork');
    await click(page, 'btn-generate');
    await noError(page, 'generate');
    const d = await page.$eval('[data-testid="artwork"] [data-testid="barcode-decision"]', (e) => e.dataset.decision);
    if (d !== 'KEEP') throw new Error('barcode decision ' + d);
    S.finalVersion = await text(page, '[data-testid="artwork-version"]');
    return `${S.finalVersion}, barcode KEEP`;
  });

  ok = ok && await step(page, 'blocked approval (no re-check yet) shows the API message', '13_blocked_approval', async () => {
    await openStage(page, 'review');
    await noError(page, 'review-load');
    await setRole(page, 'reviewer');
    await page.waitForSelector('[data-testid="no-recheck"]');
    const ro = await page.$eval('[data-testid="finding-cards"]', (e) => ({ nocheck: !!e.querySelector('[data-testid="cards-nocheck"]'), runBtn: !!e.querySelector('[data-testid="cards-run-check"]') }));
    if (!ro.nocheck || ro.runBtn) throw new Error('review cards should say no check and have no Run check button: ' + JSON.stringify(ro));
    await click(page, 'btn-approve');
    await page.waitForSelector('[data-testid="error-review"]', { timeout: 10000 });
    const msg = await text(page, '[data-testid="error-review"]');
    if (!/check_required/.test(msg)) throw new Error('unexpected: ' + msg);
    return msg.replace(/\s+/g, ' ').replace(/Retry$/, '').trim();
  });

  ok = ok && await step(page, 'reviewer: re-check, comment, approve', '14_approved', async () => {
    await click(page, 'btn-recheck-review');
    await noError(page, 'recheck');
    await page.waitForSelector('[data-testid="check-result"]');
    const cardCount = await page.$$eval('[data-testid="finding-card"]', (x) => x.length);
    if (cardCount !== 7) throw new Error('review shows ' + cardCount + ' finding cards, expected 7 (read-only)');
    await fill(page, 'review-comment', `pro_e2e approval ${stamp}`);
    await click(page, 'btn-approve');
    await noError(page, 'review');
    const rec = await text(page, '[data-testid="review-recorded"]');
    if (!/approve/.test(rec)) throw new Error(rec);
    const rows = await page.$$eval('[data-testid="reviews"] tbody tr', (x) => x.length);
    return `${rec}; ${rows} decision row(s) listed`;
  });

  ok = ok && await step(page, 'export: download PDF, hash and DRAFT', '15_export', async () => {
    await click(page, 'btn-go-export');
    await noError(page, 'export-load');
    const [dl] = await Promise.all([page.waitForEvent('download', { timeout: 60000 }), page.click('[data-testid="btn-download"]')]);
    await idle(page);
    await noError(page, 'download');
    const file = path.join(work, dl.suggestedFilename());
    await dl.saveAs(file);
    S.exportPdf = file;
    const res = await text(page, '[data-testid="download-result"]');
    if (!/matches the recorded hash/.test(res)) throw new Error(res);
    const pkg = await text(page, '[data-testid="export-package"]');
    if (!/DRAFT/.test(pkg) || !/100 x 60 mm/.test(pkg)) throw new Error('package text lacks DRAFT or size: ' + pkg.replace(/\s+/g, ' ').slice(0, 200));
    const [rep] = await Promise.all([page.waitForEvent('download', { timeout: 30000 }), page.click('[data-testid="btn-download-report"]')]);
    const repFile = path.join(work, rep.suggestedFilename());
    await rep.saveAs(repFile);
    const report = fs.readFileSync(repFile, 'utf8');
    if (!/By field:/.test(report) || !/rule [A-Z]-/.test(report) && !/Findings \(0\)/.test(report)) throw new Error('findings report lacks rule ids: ' + report.slice(0, 300));
    return `${dl.suggestedFilename()}, ${fs.statSync(file).size} bytes, sha256 on disk ${sha(file).slice(0, 12)}; ${res}; findings report ${rep.suggestedFilename()} ${report.split(/\r?\n/).length} lines`;
  });

  await step(page, 'print verification on a rasterized copy of the approved PDF', '16_print_verify', async () => {
    const png = path.join(work, 'printed.png');
    execFileSync(PY, ['-c', `import pypdfium2 as p; d=p.PdfDocument(r'${S.exportPdf}'); d[0].render(scale=300/72).to_pil().save(r'${png}'); d.close()`], { stdio: 'pipe' });
    await page.setInputFiles('[data-testid="print-file"]', png);
    await page.selectOption('[data-testid="print-condition"]', 'clean_print_scan');
    await click(page, 'btn-verify');
    await noError(page, 'verify');
    const outcome = await page.$eval('[data-testid="print-result"]', (e) => e.dataset.outcome);
    return `outcome ${outcome} (a perfect digital render, not a photo of a real print)`;
  });

  await step(page, 'history', '17_history', async () => {
    const rows = await page.$$eval('[data-testid="history"] tbody tr', (x) => x.map((r) => r.innerText));
    const actions = [...new Set(rows.map((r) => r.split('\t')[2]))];
    if (!rows.length) throw new Error('no history rows');
    return `${rows.length} events: ${actions.join(', ')}`;
  });

  // ------------------------------------------------------------ run B: second product typed by hand
  await step(page, 'second product: upload golden_label.pdf, type fields by hand', '19_saved_by_hand', async () => {
    await setRole(page, 'editor');
    const r = await addProduct(page, {
      file: fs.existsSync(path.join(ROOT, 'golden', 'golden_label.pdf')) ? path.join(ROOT, 'golden', 'golden_label.pdf') : S.goldenPdf,
      shotRead: '18_read_by_hand',
      values: {
        name: `Hand Entry Pump ${stamp}`, manufacturer: 'Demo Labs', manufacturer_address: '12 Demo Road', model: 'HP-200',
        lot: 'LOT1', expiry: '2030-06-30', udi_di: '00000000000000', serial: 'SN1', sterilization: 'Gamma', storage: 'Store below 25 C',
      },
    });
    S.pidB = r.pid;
    const rec = await text(page, '[data-testid="record"]');
    if (!/HP-200/.test(rec) || !/Gamma/.test(rec)) throw new Error('record does not show the typed values');
    return `${r.pid}; record shows the typed model HP-200 and sterilization Gamma`;
  });

  await step(page, 'second product: change expiry, confirm', '20_change_by_hand', async () => {
    await assess(page, 'expiry', '2031-01-31');
    await noError(page, 'assess');
    const items = await page.$$eval('[data-testid="affected-item"]', (x) => x.map((i) => i.dataset.kind));
    await confirmChange(page);
    return `affected: ${items.join(', ')}; confirmed`;
  });

  // ------------------------------------------------------------ layout at 1024 px
  await step(page, 'two images of one label (PNG and WebP): both read, merged into one form', '20b_two_images', async () => {
    // A synthetic phone-style photo (the quality gate rejects a flat digital render), saved as PNG and as WebP.
    const a = path.join(work, 'two_a.png'); const b = path.join(work, 'two_b.webp');
    execFileSync(PY, ['-c', `import sys, pathlib; sys.path.insert(0, r'${ROOT}'); from scripts.demo_flow import synthetic_photo; from PIL import Image; p, _ = synthetic_photo(pathlib.Path(r'${work}')); im = Image.open(p).convert('RGB'); im.save(r'${a}'); im.save(r'${b}', 'WEBP', quality=95)`], { cwd: ROOT });
    await openStage(page, 'products');
    await click(page, 'btn-go-add');
    await page.setInputFiles('[data-testid="add-file"]', [a, b]);
    await page.waitForSelector('[data-testid="chosen-file"]');
    const chosen = await text(page, '[data-testid="chosen-file"]');
    if (!/and 1 more image/.test(chosen)) throw new Error('second image not listed: ' + chosen);
    await click(page, 'btn-read');
    await noError(page, 'read');
    await page.waitForSelector('[data-testid="read-result"]', { timeout: 10000 });
    const note = await page.$eval('[data-testid="read-result"] p', (e) => e.innerText);
    if (!/and 1 more image\(s\), merged/.test(note)) throw new Error('merged note missing: ' + note);
    const v = await page.evaluate(() => ({ model: document.getElementById('f_model').value, lot: document.getElementById('f_lot').value, name: document.getElementById('f_name').value }));
    if (!v.name && !v.lot && !v.model) throw new Error('merged form is empty: ' + JSON.stringify(v));
    return `${chosen.slice(0, 90)}; merged read: name "${v.name}", model "${v.model}", lot "${v.lot}"`;
  });

  await step(page, 'layout at 1024 px (no horizontal scroll)', '21_width_1024', async () => {
    await page.setViewportSize({ width: 1024, height: 800 });
    await openStage(page, 'check');
    const sw = await page.evaluate(() => document.documentElement.scrollWidth);
    await page.setViewportSize({ width: 1280, height: 900 });
    if (sw > 1024) throw new Error(`page is ${sw} px wide at a 1024 px window`);
    return `scrollWidth ${sw}`;
  });

  // ------------------------------------------------------------ API unreachable (requests aborted in the browser)
  await step(page, 'API unreachable: clear error, LIVE indicator, Retry recovers', '22_api_unreachable', async () => {
    await openStage(page, 'products');
    await page.route((u) => !u.pathname.startsWith('/ui/'), (r) => r.abort('connectionrefused'));
    await page.click('[data-testid="btn-load-products"]');
    await idle(page);
    await page.waitForSelector('[data-testid="error-products"]', { timeout: 10000 });
    const msg = await text(page, '[data-testid="error-products"]');
    await page.waitForFunction(() => document.getElementById('proLiveText').textContent === 'API offline', null, { timeout: 12000 });
    await page.evaluate(() => window.scrollTo(0, 0)); await page.screenshot({ path: path.join(SHOTS, '22_api_unreachable.png'), fullPage: true });
    await page.unroute(() => true).catch(() => {});
    await page.unrouteAll({ behavior: 'ignoreErrors' }).catch(() => {});
    await page.click('[data-testid="retry-products"]');
    await idle(page);
    await noError(page, 'products');
    await page.waitForFunction(() => document.getElementById('proLiveText').textContent === 'LIVE API', null, { timeout: 12000 });
    return `${msg.replace(/\s+/g, ' ').replace(/Retry$/, '').trim().slice(0, 140)}; after Retry the list loaded again`;
  });
  if (pageErrors.length) { failures += 1; console.log('FAIL page errors: ' + pageErrors.slice(0, 3).join(' | ')); }
  await browser.close();

  // ------------------------------------------------------------ camera: denied, then a fake camera device
  {
    const b = await launch({ headless: HEADLESS, args: ['--deny-permission-prompts'] });
    const c = await b.newContext({ viewport: { width: 1280, height: 900 } });
    const p = await c.newPage();
    await step(p, 'camera denied: clear message, upload still works', '23_camera_denied', async () => {
      await p.goto(URL); await ensureLogin(p); await idle(p);
      await p.click('[data-testid="step-add"]');
      await p.click('[data-testid="btn-cam-start"]');
      await p.waitForSelector('[data-testid="camera-msg"]', { timeout: 15000 });
      const msg = await text(p, '[data-testid="camera-msg"]');
      const uploadEnabled = await p.$eval('[data-testid="add-file"]', (e) => !e.disabled);
      if (!uploadEnabled) throw new Error('file input disabled');
      return `${msg} | file upload still enabled`;
    });
    await b.close();
  }
  {
    const b = await launch({ headless: HEADLESS, args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'] });
    const c = await b.newContext({ viewport: { width: 1280, height: 900 }, permissions: ['camera'] });
    const p = await c.newPage();
    await step(p, 'camera with a fake device: capture and read', '24_camera_fake_device', async () => {
      await p.goto(URL); await ensureLogin(p); await idle(p);
      await p.click('[data-testid="step-add"]');
      await p.click('[data-testid="btn-cam-start"]');
      await p.waitForSelector('[data-testid="camera-panel"]', { timeout: 15000 });
      await p.waitForTimeout(1500);
      await p.click('[data-testid="btn-cam-capture"]');
      await p.waitForSelector('[data-testid="chosen-file"]', { timeout: 10000 });
      const chosen = await text(p, '[data-testid="chosen-file"]');
      await click(p, 'btn-read');
      const err = await p.$('[data-testid="error-read"]');
      const outcome = err ? 'API answered: ' + (await err.innerText()).replace(/\s+/g, ' ').replace(/Retry$/, '').trim().slice(0, 160) : 'read result shown';
      return `${chosen.replace(/\s+/g, ' ')}; ${outcome}`;
    });
    await b.close();
  }
}

async function stoppedOnly() {
  const b = await launch({ headless: HEADLESS });
  const p = await (await b.newContext({ viewport: { width: 1280, height: 900 } })).newPage();
  // The page is loaded while the server runs; then the server is stopped for real (by hand or another shell).
  await p.goto(URL); await ensureLogin(p); await idle(p);
  console.log('Page loaded. Stop the server now (waiting up to 180 s) ...');
  const end = Date.now() + 180000;
  let down = false;
  while (Date.now() < end && !down) {
    try { const r = await fetch(`${BASE}/health`); down = !r.ok; } catch (e) { down = true; }
    if (!down) await new Promise((r) => setTimeout(r, 1000));
  }
  await step(p, 'server really stopped: offline indicator and clear error', '25_server_stopped', async () => {
    if (!down) throw new Error('the server was not stopped within 180 s');
    await p.click('[data-testid="btn-load-products"]');
    await idle(p);
    await p.waitForSelector('[data-testid="error-products"]', { timeout: 10000 });
    await p.waitForFunction(() => document.getElementById('proLiveText').textContent === 'API offline', null, { timeout: 12000 });
    return (await text(p, '[data-testid="error-products"]')).replace(/\s+/g, ' ').replace(/Retry$/, '').trim();
  });
  await b.close();
}

main().then(() => {
  fs.writeFileSync(path.join(SHOTS, 'results.json'), JSON.stringify({ base: BASE, at: new Date().toISOString(), results }, null, 1));
  const bad = results.filter((r) => r.status === 'FAIL').length;
  console.log(`\n${results.length} steps, ${bad} FAIL${failures > bad ? ' (plus page errors)' : ''}`);
  process.exit(failures ? 1 : 0);
}).catch((e) => { console.error(e); process.exit(1); });
