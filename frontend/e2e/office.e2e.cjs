const { chromium } = require('playwright');
// Sprint 2 acceptance check, in a real browser:
//   prompt -> agents start working at their desks -> tasks move across kanban columns
//   -> page reload restores the same state -> everything finishes.
// Needs: backend (uvicorn), workers (app.agents.supervisor) and `npm run dev` running.
// Usage: npm run e2e  [OFFICE_URL=http://localhost:5173] [E2E_OUT=dir for screenshots]
//        (first time: npx playwright install chromium; or set PW_CHROMIUM=/path/to/chromium)
const path = require('node:path');
const fs = require('node:fs');
const BASE = process.env.OFFICE_URL ?? 'http://localhost:5173';
const S = process.env.E2E_OUT ?? path.join(__dirname, 'out');
fs.mkdirSync(S, { recursive: true });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
(async () => {
  const browser = await chromium.launch(
    process.env.PW_CHROMIUM ? { executablePath: process.env.PW_CHROMIUM } : {},
  );
  const page = await browser.newPage({ viewport: { width: 1360, height: 1000 }, deviceScaleFactor: 1 });
  const errors = [];
  page.on('console', (m) => m.type() === 'error' && errors.push(m.text()));
  page.on('response', (r) => r.status() >= 400 && errors.push(`HTTP ${r.status()} ${r.url()}`));
  page.on('pageerror', (e) => errors.push(String(e)));
  await page.goto(BASE);
  await page.waitForSelector('[data-testid="desk-fiyatlandirma"]');
  console.log('başlangıç bağlantı:', await page.textContent('[data-testid=connection]'));

  await page.click('text=+ Yeni proje');
  await page.fill('input[placeholder="Proje adı"]', 'Dolum hattı ' + Date.now());
  await page.click('text=Oluştur');
  await page.waitForFunction(() => document.querySelector('[data-testid=connection]')?.textContent === 'Canlı');
  await page.fill('input[aria-label="İş tarifi"]', 'Ekteki EPLAN projesi için teklif ve PLC yazılımı hazırla');
  await page.click('button[type=submit]');

  // 1) an agent starts working at its desk
  await page.waitForSelector('[data-testid^="desk-"][data-status="working"]', { timeout: 15000 });
  const working = await page.$$eval('[data-status="working"][data-testid^="desk-"]', (els) => els.map((e) => e.dataset.testid));
  console.log('çalışan masalar:', working, '| bağlantı:', await page.textContent('[data-testid=connection]'));
  await page.waitForSelector('[data-testid=speech]', { timeout: 10000 });
  console.log('konuşma balonu:', await page.textContent('[data-testid=speech]'));
  await page.screenshot({ path: `${S}/ofis-calisiyor.png` });

  // 2) follow one task through the columns
  const bomCard = page.locator('li:has(> div:text-is("Malzeme listesini (BOM) çıkar"))');
  const seen = [];
  const deadline = Date.now() + 40000;
  while (Date.now() < deadline) {
    const col = await bomCard.evaluate((li) => li.closest('[data-testid^=column-]').dataset.testid).catch(() => null);
    if (col && seen[seen.length - 1] !== col) seen.push(col);
    if (col === 'column-done') break;
    await sleep(150);
  }
  console.log('BOM görevinin sütunları:', seen.join(' → '));

  // 3) reload mid-run: state must come back
  const counts = async () => page.$$eval('[data-testid^=column-]', (cols) =>
    Object.fromEntries(cols.map((c) => [c.dataset.testid.replace('column-', ''), c.querySelectorAll('li').length])));
  const before = await counts();
  const urlBefore = page.url();
  await page.reload();
  await page.waitForFunction(() => document.querySelector('[data-testid=connection]')?.textContent === 'Canlı');
  const after = await counts();
  console.log('yenilemeden önce:', JSON.stringify(before));
  console.log('yenilemeden sonra:', JSON.stringify(after), '| aynı URL:', page.url() === urlBefore);
  const total = (c) => Object.values(c).reduce((a, b) => a + b, 0);
  if (total(after) !== 10 || after.done < before.done) throw new Error('durum geri gelmedi');

  // 4) wait for everything to finish
  await page.waitForFunction(() => document.querySelectorAll('[data-testid=column-done] li').length === 10, null, { timeout: 60000 });
  console.log('bitti:', JSON.stringify(await counts()));
  const idle = await page.$$eval('[data-testid^="desk-"]', (els) => els.map((e) => e.dataset.status));
  console.log('masa durumları:', idle.join(','));
  await page.screenshot({ path: `${S}/ofis-bitti.png`, fullPage: true });

  await page.click('[data-testid="desk-plc-yazilim"]');
  await page.waitForSelector('[data-testid=agent-panel]');
  await page.screenshot({ path: `${S}/ajan-paneli.png` });
  console.log('konsol hataları:', errors.length ? errors : 'yok');
  if (errors.length) throw new Error('konsolda hata var');
  console.log('Sprint 2 tarayıcı kontrolü: GEÇTİ');
  await browser.close();
})().catch((e) => { console.error('HATA', e); process.exit(1); });
