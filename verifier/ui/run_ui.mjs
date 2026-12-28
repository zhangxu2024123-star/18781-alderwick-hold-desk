#!/usr/bin/env node
/**
 * Real-browser acceptance evidence for the Alderwick Hold Desk.
 *
 * Drives the candidate's own React bundle (served by the candidate FastAPI app)
 * in headless Chromium through playwright-core. Every check boots a fresh
 * candidate process with a fresh seeded SQLite file. No DOM mocking, no route
 * stubbing of API responses — only one deliberately dropped *response* in UI05
 * to simulate a lost acknowledgement after the server committed.
 *
 * Usage:
 *   node ui/run_ui.mjs --workspace ../solution/workspace --json ../reports/ui.json \
 *        [--screenshots ../evidence/screenshots/reference] [--python <python.exe>]
 */
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { execFileSync, spawn, spawnSync } from 'node:child_process';
import { chromium } from 'playwright-core';

// When launched by run_verifier.py we get a workspace-local temp dir.  Using
// the process-wide %TEMP% from a Python->Node child can be EPERM on this host.
if (process.env.ALDER_RUNTIME_TMP) {
  fs.mkdirSync(process.env.ALDER_RUNTIME_TMP, { recursive: true });
  process.env.TEMP = process.env.ALDER_RUNTIME_TMP;
  process.env.TMP = process.env.ALDER_RUNTIME_TMP;
  process.env.TMPDIR = process.env.ALDER_RUNTIME_TMP;
}

// ----------------------------------------------------------------------- args

function parseArgs(argv) {
  const args = {};
  for (let i = 0; i < argv.length; i += 1) {
    const token = argv[i];
    if (token.startsWith('--')) {
      const key = token.slice(2);
      const next = argv[i + 1];
      if (next === undefined || next.startsWith('--')) args[key] = true;
      else { args[key] = next; i += 1; }
    }
  }
  return args;
}

const args = parseArgs(process.argv.slice(2));
const workspace = path.resolve(args.workspace || path.join(process.cwd(), '..', 'workspace'));
const python = path.resolve(args.python || process.env.CANDIDATE_PYTHON || path.join(process.cwd(), '..', '.venv', 'Scripts', 'python.exe'));
const screenshotsDir = args.screenshots ? path.resolve(args.screenshots) : null;
const jsonOut = args.json ? path.resolve(args.json) : null;
const label = args.label || path.basename(path.dirname(workspace)) || 'candidate';

if (screenshotsDir) fs.mkdirSync(screenshotsDir, { recursive: true });

function findChromium() {
  if (args.chromium) return path.resolve(args.chromium);
  if (process.env.ALDER_CHROMIUM) return process.env.ALDER_CHROMIUM;
  const roots = [
    process.env.LOCALAPPDATA ? path.join(process.env.LOCALAPPDATA, 'ms-playwright') : null,
    path.join(os.homedir(), 'AppData', 'Local', 'ms-playwright'),
    path.join(os.homedir(), '.cache', 'ms-playwright'),
  ].filter(Boolean);
  for (const root of roots) {
    if (!fs.existsSync(root)) continue;
    const entries = fs.readdirSync(root).filter((name) => /^chromium-\d+$/.test(name)).sort().reverse();
    for (const entry of entries) {
      for (const candidate of ['chrome-win64/chrome.exe', 'chrome-win/chrome.exe', 'chrome-linux/chrome', 'chrome-linux64/chrome']) {
        const exe = path.join(root, entry, candidate);
        if (fs.existsSync(exe)) return exe;
      }
    }
  }
  return undefined; // let playwright-core resolve its own registry
}

// -------------------------------------------------------------------- helpers

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function freePort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.once('error', reject);
    server.listen(0, '127.0.0.1', () => {
      const { port } = server.address();
      server.close(() => resolve(port));
    });
  });
}

async function startServer() {
  // Create the DB directory with the same Python interpreter that will run the
  // candidate: on this Windows host, directories created by Node inherit an ACL
  // that Python's sqlite cannot write into, while Python-created temp dirs work.
  const tempDir = execFileSync(python, ['-c', "import tempfile; print(tempfile.mkdtemp(prefix='alder-ui-db-'))"],
    { encoding: 'utf8' }).trim();
  const tmp = tempDir || fs.mkdtempSync(path.join(os.tmpdir(), 'alder-ui-'));
  const port = await freePort();
  const base = `http://127.0.0.1:${port}`;
  const logDir = fs.mkdtempSync(path.join(os.tmpdir(), 'alder-ui-log-'));
  const logPath = path.join(logDir, 'server.log');
  const logFd = fs.openSync(logPath, 'w');
  const child = spawn(python, ['-m', 'uvicorn', 'backend.main:app', '--host', '127.0.0.1', '--port', String(port),
    '--log-level', 'warning', '--no-access-log'], {
    cwd: workspace,
    env: { ...process.env, ALDER_DB_PATH: path.join(tmp, 'desk.sqlite3'), PYTHONDONTWRITEBYTECODE: '1' },
    stdio: ['ignore', logFd, logFd],
  });
  let exited = false;
  child.once('exit', () => { exited = true; });
  const deadline = Date.now() + 30000;
  let healthy = false;
  while (Date.now() < deadline) {
    if (exited) break;
    try {
      const response = await fetch(`${base}/api/health`);
      if (response.status === 200) { healthy = true; break; }
    } catch (error) { /* not up yet */ }
    await sleep(100);
  }
  if (!healthy) {
    try { child.kill(); } catch (error) { /* ignore */ }
    fs.closeSync(logFd);
    const log = fs.existsSync(logPath) ? fs.readFileSync(logPath, 'utf8') : '';
    throw new Error(`candidate server did not start for ${workspace}\n${log.slice(-3000)}`);
  }
  return {
    base,
    async stop() {
      try {
        if (process.platform === 'win32') {
          spawnSync('taskkill', ['/pid', String(child.pid), '/T', '/F'], { stdio: 'ignore' });
        } else {
          child.kill();
        }
      } catch (error) { /* ignore */ }
      await sleep(120);
      try { fs.closeSync(logFd); } catch (error) { /* ignore */ }
      // Best-effort tidy-up for direct runs (runner mode removes its runtime dir wholesale).
      try { fs.rmSync(tmp, { recursive: true, force: true }); } catch (error) { /* ignore */ }
      try { fs.rmSync(logDir, { recursive: true, force: true }); } catch (error) { /* ignore */ }
    },
  };
}

async function waitFor(fn, { timeout = 9000, interval = 100, label: what = 'condition' } = {}) {
  const started = Date.now();
  let lastError = null;
  while (Date.now() - started < timeout) {
    try {
      const value = await fn();
      if (value) return value;
    } catch (error) { lastError = error; }
    await sleep(interval);
  }
  throw new Error(`timed out after ${timeout} ms waiting for ${what}${lastError ? ` (${lastError.message})` : ''}`);
}

const toolCards = (page) => page.locator('[data-testid="tool-card"]');
const holdRows = (page) => page.locator('[data-testid="hold-row"]');

async function toolIds(page) {
  return toolCards(page).evaluateAll((elements) => elements.map((el) => el.getAttribute('data-tool-id')));
}

async function toolNames(page) {
  return toolCards(page).evaluateAll((elements) => elements.map((el) => (el.querySelector('h3')?.textContent || '').trim()));
}

async function holdState(page, holdId) {
  // CSS uppercases the state chip; read textContent so comparisons are stable.
  return (await page.getByTestId(`hold-state-${holdId}`).textContent()).trim().toLowerCase();
}

async function loginAs(page, base, demoKey) {
  await page.goto(`${base}/`, { waitUntil: 'domcontentloaded' });
  await page.getByTestId('login-token').waitFor({ timeout: 10000 });
  await page.getByTestId(`demo-${demoKey}`).click();
  await page.getByTestId('whoami').waitFor({ timeout: 10000 });
  await waitFor(async () => (await toolCards(page).count()) > 0, { label: 'tool cards after login' });
}

async function apiGet(base, path, token) {
  const response = await fetch(`${base}${path}`, { headers: { Authorization: `Bearer ${token}` } });
  if (!response.ok) throw new Error(`GET ${path} -> ${response.status}`);
  return response.json();
}

// ---------------------------------------------------------------------- checks

const checks = [];
const screenshotFiles = [];

async function shot(page, name) {
  if (!screenshotsDir) return;
  const file = path.join(screenshotsDir, name);
  await page.screenshot({ path: file, fullPage: false });
  screenshotFiles.push(path.basename(file));
}

async function runCheck(browser, id, name, fn) {
  const started = Date.now();
  const result = { id, name, ok: false, durationMs: 0, error: null, screenshots: [] };
  let pageErrors = [];
  let consoleErrors = [];
  const before = screenshotFiles.length;
  try {
    const outcome = await fn(browser);
    result.pageErrors = pageErrors;
    result.consoleErrors = consoleErrors;
    if (outcome && outcome.note) result.note = outcome.note;
    result.ok = true;
  } catch (error) {
    result.error = String(error && error.message ? error.message : error).slice(0, 1200);
    result.pageErrors = pageErrors;
    result.consoleErrors = consoleErrors;
    try {
      if (screenshotsDir) await shot(browser.__lastPage, `fail-${id}.png`).catch(() => {});
    } catch (error) { /* ignore */ }
  }
  result.durationMs = Date.now() - started;
  result.screenshots = screenshotFiles.slice(before);
  checks.push(result);
  process.stdout.write(`${result.ok ? 'PASS' : 'FAIL'} ${id} ${name} (${result.durationMs} ms)${result.error ? ` — ${result.error.split('\n')[0]}` : ''}\n`);
}

async function newPage(browser, base) {
  const context = await browser.newContext({ viewport: { width: 1480, height: 1080 }, deviceScaleFactor: 1 });
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  const pageErrors = [];
  const consoleErrors = [];
  page.on('pageerror', (error) => pageErrors.push(String(error)));
  page.on('console', (message) => { if (message.type() === 'error') consoleErrors.push(message.text()); });
  browser.__lastPage = page;
  return { context, page, pageErrors, consoleErrors };
}

// UI01 — legacy happy path: login, catalogue paging, search and queue render.
async function ui01(browser) {
  const server = await startServer();
  const { context, page, pageErrors, consoleErrors } = await newPage(browser, server.base);
  try {
    await page.goto(`${server.base}/`, { waitUntil: 'domcontentloaded' });
    await page.getByTestId('login-token').waitFor();
    await shot(page, '01-login.png');
    await page.getByTestId('demo-staff').click();
    await page.getByTestId('whoami').waitFor();
    await waitFor(async () => (await toolCards(page).count()) === 8, { label: '8 tool cards on page 1' });
    let ids = await toolIds(page);
    if (ids[0] !== 'TL-012') throw new Error(`first tool should be TL-012 Bench grinder, got ${ids[0]}`);
    await shot(page, '02-catalogue.png');
    await page.getByTestId('tools-next').click();
    await waitFor(async () => (await toolCards(page).count()) === 6, { label: '6 tool cards on page 2' });
    ids = await toolIds(page);
    if (ids[0] !== 'TL-008') throw new Error(`page 2 should start with TL-008, got ${ids[0]}`);
    await page.getByTestId('tools-prev').click();
    await waitFor(async () => (await toolCards(page).count()) === 8, { label: 'back to 8 tool cards' });
    await page.getByTestId('search-input').fill('drill');
    await waitFor(async () => (await toolCards(page).count()) === 1, { label: 'one search result for drill' });
    const names = await toolNames(page);
    if (names[0] !== 'Cordless drill kit') throw new Error(`search drill should show Cordless drill kit, got ${names[0]}`);
    await shot(page, '03-catalogue-search.png');
    await waitFor(async () => (await holdRows(page).count()) === 10, { label: '10 seeded hold rows' });
    if (pageErrors.length) throw new Error(`page errors: ${pageErrors.join(' | ')}`);
    return { pageErrors, consoleErrors };
  } finally {
    await context.close();
    await server.stop();
  }
}

// UI02 — after creating a hold the queue must show it without a manual reload.
async function ui02(browser) {
  const server = await startServer();
  const { context, page, pageErrors, consoleErrors } = await newPage(browser, server.base);
  try {
    await loginAs(page, server.base, 'petra');
    await page.getByTestId('request-TL-007').click();
    await page.getByTestId('hold-form').waitFor();
    await page.getByTestId('hold-note').fill('balcony herbs');
    await page.getByTestId('hold-submit').click();
    await page.getByTestId('hold-form').waitFor({ state: 'detached' });
    await waitFor(async () => (await toolCards(page).count()) > 0, { label: 'catalogue still visible' });
    // The new hold is H-1011 in a fresh seeded database. It must appear in the
    // already-open queue without clicking Refresh or reloading the page.
    await waitFor(async () => (await page.getByTestId('hold-state-H-1011').count()) === 1,
      { timeout: 7000, label: 'new hold H-1011 in the holds table' });
    const state = await holdState(page, 'H-1011');
    if (state !== 'requested') throw new Error(`new hold state should be requested, got ${state}`);
    const rowText = await page.locator('[data-testid="hold-row"][data-hold-id="H-1011"]').innerText();
    if (!rowText.includes('balcony herbs')) throw new Error('new hold row is missing its note');
    if (pageErrors.length) throw new Error(`page errors: ${pageErrors.join(' | ')}`);
    await shot(page, '04-hold-created.png');
    return { pageErrors, consoleErrors };
  } finally {
    await context.close();
    await server.stop();
  }
}

// UI03 — approving must refresh the catalogue's availability without a reload.
async function ui03(browser) {
  const server = await startServer();
  const { context, page, pageErrors, consoleErrors } = await newPage(browser, server.base);
  try {
    await loginAs(page, server.base, 'staff');
    const before = (await page.getByTestId('tool-available-TL-001').innerText()).trim();
    if (before !== '2') throw new Error(`TL-001 should start with 2 free, got ${before}`);
    await page.getByTestId('cancel-H-1001').click();
    await waitFor(async () => (await holdState(page, 'H-1001')) === 'cancelled',
      { label: 'hold H-1001 cancelled' });
    await waitFor(async () => (await page.getByTestId('tool-available-TL-001').innerText()).trim() === '3',
      { timeout: 6000, label: 'TL-001 free count rises to 3 without reload' });
    if (pageErrors.length) throw new Error(`page errors: ${pageErrors.join(' | ')}`);
    await shot(page, '05-cancel-refreshes-availability.png');
    return { pageErrors, consoleErrors };
  } finally {
    await context.close();
    await server.stop();
  }
}

// UI04 — stale desk: optimistic approve must roll back on VERSION_CONFLICT.
async function ui04(browser) {
  const server = await startServer();
  const a = await newPage(browser, server.base);
  const b = await newPage(browser, server.base);
  try {
    await loginAs(a.page, server.base, 'staff');
    await loginAs(b.page, server.base, 'staff');
    await waitFor(async () => (await a.page.getByTestId('hold-state-H-1005').count()) === 1);
    await waitFor(async () => (await b.page.getByTestId('hold-state-H-1005').count()) === 1);
    const bStateBefore = await holdState(b.page, 'H-1005');
    if (bStateBefore !== 'requested') throw new Error(`desk B should see H-1005 requested, got ${bStateBefore}`);

    // Desk A cancels the request. Desk B never refreshes, so its row is stale.
    await a.page.getByTestId('cancel-H-1005').click();
    await waitFor(async () => (await holdState(a.page, 'H-1005')) === 'cancelled',
      { label: 'desk A sees H-1005 cancelled' });

    await b.page.getByTestId('approve-H-1005').click();
    await waitFor(async () => (await b.page.getByTestId('conflict-banner').count()) === 1,
      { timeout: 7000, label: 'conflict banner on desk B' });
    await waitFor(async () => (await holdState(b.page, 'H-1005')) === 'cancelled',
      { timeout: 7000, label: 'desk B rolls back to the server state cancelled' });
    const banner = await b.page.getByTestId('conflict-banner').innerText();
    if (!/changed on another desk/i.test(banner)) throw new Error(`unexpected conflict banner: ${banner}`);

    const serverHolds = await apiGet(server.base, '/api/holds?page_size=50', 'alder-demo-staff-mira');
    const current = serverHolds.items.find((row) => row.id === 'H-1005');
    if (!current || current.state !== 'cancelled' || current.version !== 2) {
      throw new Error(`server state for H-1005 should be cancelled v2, got ${JSON.stringify(current)}`);
    }
    if (b.pageErrors.length || a.pageErrors.length) {
      throw new Error(`page errors: ${[...a.pageErrors, ...b.pageErrors].join(' | ')}`);
    }
    await shot(b.page, '06-conflict-rollback.png');
    return { pageErrors: [...a.pageErrors, ...b.pageErrors], consoleErrors: [...a.consoleErrors, ...b.consoleErrors] };
  } finally {
    await a.context.close();
    await b.context.close();
    await server.stop();
  }
}

// UI05 — lost acknowledgement: the retry must reuse the exact intent key.
async function ui05(browser) {
  const server = await startServer();
  const { context, page, pageErrors, consoleErrors } = await newPage(browser, server.base);
  try {
    await loginAs(page, server.base, 'petra');
    const postKeys = [];
    page.on('request', (request) => {
      if (request.method() === 'POST' && new URL(request.url()).pathname === '/api/holds') {
        postKeys.push(request.headers()['idempotency-key'] || '');
      }
    });
    await page.getByTestId('request-TL-007').click();
    await page.getByTestId('hold-form').waitFor();
    await page.getByTestId('hold-note').fill('lost response retry');

    let intercepted = 0;
    await page.route('**/api/holds', async (route) => {
      if (route.request().method() === 'POST' && intercepted === 0) {
        intercepted += 1;
        const upstream = await route.fetch(); // server commits and replies …
        if (upstream.status() !== 201) throw new Error(`lost-response setup expected 201, got ${upstream.status()}`);
        await route.abort('failed'); // … but the browser never sees the reply
      } else {
        await route.continue();
      }
    });

    await page.getByTestId('hold-submit').click();
    await waitFor(async () => (await page.getByTestId('form-error').count()) === 1,
      { timeout: 7000, label: 'network error message after dropped response' });
    await page.getByTestId('hold-retry').waitFor({ state: 'visible', timeout: 4000 });
    await shot(page, '07-lost-response.png');
    // The server already committed the hold; exactly one must exist right now.
    let holdings = await apiGet(server.base, '/api/holds?page_size=50', 'alder-demo-member-petra');
    let matching = holdings.items.filter((row) => row.note === 'lost response retry');
    if (matching.length !== 1) throw new Error(`after lost response expected 1 committed hold, got ${matching.length}`);

    await page.getByTestId('hold-retry').click();
    await page.getByTestId('hold-form').waitFor({ state: 'detached', timeout: 8000 });
    await waitFor(async () => (await page.getByTestId('hold-state-H-1011').count()) === 1,
      { timeout: 7000, label: 'retried hold H-1011 visible after replay' });
    await shot(page, '08-retry-recovered.png');

    if (postKeys.length !== 2) throw new Error(`expected 2 POST attempts, saw ${postKeys.length}: ${JSON.stringify(postKeys)}`);
    if (!postKeys[0] || postKeys[0] !== postKeys[1]) {
      throw new Error(`retry must reuse the Idempotency-Key, got ${JSON.stringify(postKeys)}`);
    }
    holdings = await apiGet(server.base, '/api/holds?page_size=50', 'alder-demo-member-petra');
    matching = holdings.items.filter((row) => row.note === 'lost response retry');
    if (matching.length !== 1) throw new Error(`after retry expected exactly one hold, got ${matching.length}`);
    if (matching[0].id !== 'H-1011' || matching[0].state !== 'requested') {
      throw new Error(`unexpected replayed hold: ${JSON.stringify(matching[0])}`);
    }
    if (pageErrors.length) throw new Error(`page errors: ${pageErrors.join(' | ')}`);
    // The dropped response is expected to log one browser network error.
    const unexpectedConsole = consoleErrors.filter((text) => !/ERR_FAILED|Failed to load resource/i.test(text));
    if (unexpectedConsole.length) throw new Error(`unexpected console errors: ${unexpectedConsole.join(' | ')}`);
    return {
      pageErrors,
      consoleErrors,
      note: 'one intentional ERR_FAILED console line from the dropped acknowledgement',
    };
  } finally {
    await context.close();
    await server.stop();
  }
}

// UI06 — a slower older search response must never overwrite the newest query.
async function ui06(browser) {
  const server = await startServer();
  const { context, page, pageErrors, consoleErrors } = await newPage(browser, server.base);
  try {
    await loginAs(page, server.base, 'staff');
    let delayed = 0;
    await page.route(/\/api\/tools\?/, async (route) => {
      let search = null;
      try { search = new URL(route.request().url()).searchParams.get('search'); } catch (error) { /* ignore */ }
      if (search === 'la' && delayed === 0) {
        delayed += 1;
        await sleep(1300);
        try { await route.continue(); } catch (error) { /* request was aborted by the page */ }
      } else {
        try { await route.continue(); } catch (error) { /* ignore */ }
      }
    });
    const input = page.getByTestId('search-input');
    await input.click();
    await input.pressSequentially('la', { delay: 70 });
    await sleep(430); // let the (reference) debounce start the "la" request
    await input.press('w');
    await waitFor(async () => {
      const names = await toolNames(page);
      return names.length === 1 && names[0] === 'Lawn aerator';
    }, { timeout: 7000, label: 'newest query law shows only Lawn aerator' });
    await sleep(1700); // wait for the stale "la" response to arrive
    const names = await toolNames(page);
    if (names.length !== 1 || names[0] !== 'Lawn aerator') {
      throw new Error(`stale search response overwrote the latest query: ${JSON.stringify(names)}`);
    }
    if (delayed !== 1) {
      // A reference that debounces so well the "la" request never starts is also correct.
      // We still require the final result to be right; this is informational only.
    }
    if (pageErrors.length) throw new Error(`page errors: ${pageErrors.join(' | ')}`);
    await shot(page, '09-search-latest-wins.png');
    return { pageErrors, consoleErrors };
  } finally {
    await context.close();
    await server.stop();
  }
}

// ------------------------------------------------------------------------ main

async function main() {
  const started = Date.now();
  const executablePath = findChromium();
  const report = {
    label, workspace, startedAt: new Date().toISOString(), allOk: false, evaluated: 0, passed: 0, failed: 0,
    durationMs: 0, checks, browser: { name: 'chromium', executablePath: executablePath || null },
  };
  let browser = null;
  try {
    browser = await chromium.launch({ headless: true, executablePath, args: ['--disable-gpu', '--hide-scrollbars'] });
    report.browser.version = browser.version();

    const suite = [
      ['UI01', 'login, catalogue paging, search and seeded queue render', ui01],
      ['UI02', 'a created hold appears in the open queue without reload', ui02],
      ['UI03', 'cancelling an approved hold refreshes catalogue availability without reload', ui03],
      ['UI04', 'stale-desk optimistic approval rolls back on VERSION_CONFLICT', ui04],
      ['UI05', 'lost acknowledgement retry reuses one Idempotency-Key', ui05],
      ['UI06', 'out-of-order search response cannot overwrite newest query', ui06],
    ];
    const only = args.only ? String(args.only).split(',').map((value) => value.trim()) : null;
    report.suiteSize = suite.length;
    for (const [id, title, fn] of suite) {
      if (only && !only.includes(id)) continue;
      await runCheck(browser, id, title, fn);
    }
  } catch (error) {
    report.fatal = String(error && error.stack ? error.stack : error).slice(0, 3000);
    process.stdout.write(`FATAL ${report.fatal}\n`);
  } finally {
    if (browser) await browser.close().catch(() => {});
  }

  report.evaluated = checks.length;
  report.passed = checks.filter((check) => check.ok).length;
  report.failed = checks.length - report.passed;
  report.durationMs = Date.now() - started;
  report.allOk = report.failed === 0 && checks.length === (report.suiteSize || 6);
  report.screenshots = screenshotFiles;

  if (jsonOut) {
    fs.mkdirSync(path.dirname(jsonOut), { recursive: true });
    fs.writeFileSync(jsonOut, JSON.stringify(report, null, 2), 'utf8');
  }
  process.stdout.write(`UI ${report.passed}/${report.evaluated} passed in ${report.durationMs} ms; allOk=${report.allOk}\n`);
  // Explicit exit: playwright-core can leave a quiet driver handle open on
  // Windows after browser.close(), which would keep the process alive forever.
  process.exit(report.allOk ? 0 : 1);
}

main().catch((error) => {
  process.stderr.write(`UI runner crashed: ${error && error.stack ? error.stack : error}\n`);
  process.exit(2);
});
