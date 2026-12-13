const { chromium } = require('playwright');
// Sprint 2-4 acceptance check, in a real browser:
//   (Sprint 4) the prompt goes with an EPLAN export -> uploads list, open question answered,
//   the pricing agent's quote Excel appears under "Çıktılar" and downloads.
//   prompt -> one planning task -> the Proje Müdürü's plan lands on the board
//   -> agents start working at their desks -> tasks move across kanban columns
//   -> page reload restores the same state -> everything finishes -> cost is shown.
// Needs: backend (uvicorn), workers (app.agents.supervisor) and `npm run dev` running.
// With LLM_MODE=fake the planner uses its card's fixed plan (9 tasks); with a real model
// the plan differs, so set EXPECT_TASKS (default 10 = planning task + 9).
// Usage: npm run e2e  [OFFICE_URL=http://localhost:5173] [E2E_OUT=dir for screenshots]
//        (first time: npx playwright install chromium; or set PW_CHROMIUM=/path/to/chromium)
const path = require('node:path');
const fs = require('node:fs');
const BASE = process.env.OFFICE_URL ?? 'http://localhost:5173';
const S = process.env.E2E_OUT ?? path.join(__dirname, 'out');
fs.mkdirSync(S, { recursive: true });
const EXPECT = Number(process.env.EXPECT_TASKS ?? 10);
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
  await page.setInputFiles('[data-testid=file-input]',
    path.join(__dirname, '../../backend/tests/fixtures/projects/konveyor/teileliste.xml'));
  await page.waitForSelector('[data-testid=attached-files] li');
  await page.fill('input[aria-label="İş tarifi"]', 'Ekteki EPLAN projesi için teklif ve PLC yazılımı hazırla');
  await page.click('button[type=submit]');
  await page.waitForSelector('[data-testid=uploads] li:has-text("teileliste.xml")', { timeout: 10000 });
  console.log('yüklenen dosya listede: teileliste.xml');

  // 0) one planning task first, then the plan arrives under it
  await page.waitForSelector('li:has(> div:text-is("Talebi incele ve işi planla"))', { timeout: 10000 });
  await page.waitForFunction(() => document.querySelectorAll('[data-testid^=column-] li').length > 1, null, { timeout: 30000 });
  console.log('plan panoda:', await page.$$eval('[data-testid^=column-] li', (l) => l.length), 'görev');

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
  if (total(after) !== EXPECT || after.done < before.done) throw new Error('durum geri gelmedi');

  // 4) wait for everything to finish
  await page.waitForFunction((n) => document.querySelectorAll('[data-testid=column-done] li').length === n, EXPECT, { timeout: 90000 });
  await sleep(3000); // nothing may be added after the last task finishes
  const final = await counts();
  console.log('bitti:', JSON.stringify(final));
  if (total(final) !== EXPECT || final.done !== EXPECT) throw new Error('beklenmeyen ek görev');
  const idle = await page.$$eval('[data-testid^="desk-"]', (els) => els.map((e) => e.dataset.status));
  console.log('masa durumları:', idle.join(','));
  // 5) cost is visible: project total in the header, per task on the cards
  const cost = await page.textContent('[data-testid=project-cost]');
  const taskCosts = await page.$$eval('[data-testid=task-cost]', (els) => els.length);
  console.log('proje maliyeti:', cost, '| maliyetli görev kartı:', taskCosts);
  if (!/\d/.test(cost) || /\$0,00$/.test(cost.trim()) || taskCosts === 0) throw new Error('maliyet görünmüyor');
  await page.screenshot({ path: `${S}/ofis-bitti.png`, fullPage: true });

  // 6) Sprint 4: open question answered, quote Excel downloadable
  const answerBox = page.locator('[data-testid=open-questions] input').first();
  await answerBox.fill('IP54');
  await page.click('[data-testid=open-questions] button:text("Cevapla")');
  await page.waitForSelector('[data-testid=open-questions] li:has-text("✓ IP54")', { timeout: 10000 });
  console.log('açık soru cevaplandı: IP54');
  const link = page.locator('[data-testid=artifacts] a:has-text("teklif.xlsx")');
  await link.waitFor({ timeout: 10000 });
  const [download] = await Promise.all([page.waitForEvent('download'), link.click()]);
  const file = await download.path();
  const bytes = fs.readFileSync(file);
  if (bytes.subarray(0, 2).toString() !== 'PK') throw new Error('Excel indirilemedi');
  console.log('teklif Excel indirildi:', download.suggestedFilename(), bytes.length, 'bayt');
  await page.locator('[data-testid=project-panel]').screenshot({ path: `${S}/proje-paneli.png` });

  await page.click('[data-testid="desk-proje-muduru"]');
  await page.waitForSelector('[data-testid=agent-panel]');
  await page.screenshot({ path: `${S}/ajan-paneli.png` });
  console.log('konsol hataları:', errors.length ? errors : 'yok');
  if (errors.length) throw new Error('konsolda hata var');
  console.log('ajan harcaması:', await page.textContent('[data-testid=agent-cost]'));
  console.log('Sprint 4 tarayıcı kontrolü: GEÇTİ');
  await browser.close();
})().catch((e) => { console.error('HATA', e); process.exit(1); });
