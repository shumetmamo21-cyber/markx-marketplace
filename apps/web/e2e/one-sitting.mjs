// A new shop puts up its products in one sitting (D-147): in Amharic only, on a 360-pixel
// phone, against a running API (8000) and web app (3000) filled by scripts/seed_demo.py
// (DEMO data):
//
//   node e2e/one-sitting.mjs [screenshot-folder]
//
// 1. The Seller centre of a shop that was just approved begins with "Your first steps".
// 2. The form asks in Amharic; English is folded away and never needed. The photos show at
//    once, any of them is made the first by the keyboard, and one is taken out.
// 3. The phone throws the page away: the words and numbers stand there again, the page says
//    that the photos must be chosen again, and the yes to the list of things never sold is
//    asked anew.
// 4. The first product is published, the second is made from it, the third from the second.
//    The third's answer is lost with the page: it is found again, not sent twice; nor is one
//    whose price was corrected meanwhile, and nothing the shop wrote is thrown away.
//    A name in Latin letters is copied and corrected as one text; "Try again" waits for the
//    photos; an answer that came without its words counts as lost.
// 5. Buyers read them in both languages under a short address, find them by their Amharic
//    name, and see the photo that was made the first.
// 6. The steps are ticked by themselves, and the box goes with the last one.
// 7. A private link is never kept, and nothing is after signing out.
//
// Each run leaves one new demo shop with three products.
import { spawnSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

import { accessible, BASE, caller, expect, fits, main, nothingElseWentWrong, PHONE, same, watch } from './phone.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const [shots] = process.argv.slice(2);
const words = Object.fromEntries(['am', 'en'].map((lang) => [lang, JSON.parse(readFileSync(new URL(`../messages/${lang}.json`, import.meta.url), 'utf8'))]));
const am = words.am;
const l = am.listings;
const digits = (count) => Array.from({ length: count }, () => randomInt(10)).join('');
const RUN = digits(4);
const NAMES = [`ጥቁር የቆዳ ቦርሳ ${RUN}`, `ቡናማ የቆዳ ቦርሳ ${RUN}`, `ቀይ የቆዳ ቦርሳ ${RUN}`];
const WORDS = 'በእጅ የተሰፋ እውነተኛ ቆዳ፣ ሁለት ኪስ ያለው።';
const shot = (page, name) => (shots ? page.screenshot({ path: `${shots}/one-sitting-${name}.png`, fullPage: true }) : null);
const say = (text, values) => Object.entries(values).reduce((all, [key, value]) => all.replaceAll(`{${key}}`, String(value)), text);
const python = (args, script) => {
  const done = spawnSync('uv', ['run', 'python', ...args, ...(script ? ['-c', script] : [])], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(done.status === 0, `the preparation: ${`${done.stdout}${done.stderr}`.slice(-800)}`);
};

const browser = await chromium.launch();
try {
  // What a phone's camera gives: larger than MarkX keeps, each of another colour.
  const studio = await (await browser.newContext({ viewport: { width: 1000, height: 750 } })).newPage();
  const photo = async (name, colour) => {
    await studio.setContent(`<body style="margin:0;background:#e9e4da;display:grid;place-items:center;height:100vh"><svg width="620" height="560" viewBox="0 0 62 56"><path d="M20 18v-6a11 11 0 0122 0v6" fill="none" stroke="${colour}" stroke-width="3"/><rect x="5" y="17" width="52" height="36" rx="5" fill="${colour}"/><rect x="5" y="17" width="52" height="13" rx="5" fill="#0003"/><rect x="28" y="27" width="6" height="7" rx="1.5" fill="#d9b45b"/></svg></body>`);
    return { name: `${name}.jpg`, mimeType: 'image/jpeg', buffer: await studio.screenshot({ type: 'jpeg', quality: 90 }) };
  };
  const [black, grey, blue, brown, red] = [await photo('black', '#1c1c1c'), await photo('grey', '#777777'), await photo('blue', '#1f4fb0'), await photo('brown', '#7a4a22'), await photo('red', '#b3231d')];

  // A new shop, that staff have just approved.
  const shop = await (await browser.newContext({ ...PHONE, ...(shots ? { deviceScaleFactor: 2 } : {}) })).newPage();
  watch(shop, 'the shop');
  const phone = `0915${digits(6)}`;
  await shop.goto(`${BASE}/am/sign-in?next=/am/seller`);
  const call = caller(shop);
  expect((await call('POST', '/api/v1/auth/otp/request', { phone, language: 'am' })).status < 300, 'a code');
  const code = (await call('GET', `/api/v1/dev/sms-inbox?phone=${phone}`)).body.at(-1).text.match(/\b\d{6}\b/)[0];
  expect((await call('POST', '/api/v1/auth/otp/verify', { phone, code })).status === 200, 'signing in');
  const applied = await call('POST', '/api/v1/seller/applications', {
    kind: 'business', legal_name: 'ሰላም ቆዳ ኃ.የተ.የግ.ማ (DEMO)', trade_name: `ሰላም ቆዳ ${RUN}`, tin: `9${digits(9)}`, licence_number: 'AA/14/2/000123/2018',
    contact_phone: phone, shop_address: 'መርካቶ፣ ቆዳ ተራ፣ ሱቅ 12',
  });
  expect(applied.status === 201, `an application: ${applied.status} ${JSON.stringify(applied.body)}`);
  const id = applied.body.id;
  python(['-c', `import sys, uuid
from datetime import UTC, datetime
from markx.core.db import session_scope
from markx.payments import models
from markx.sellers.models import Seller
with session_scope() as db:
    shop = db.get(Seller, uuid.UUID(sys.argv[1]))
    shop.review_state, shop.status, shop.verification_level, shop.reviewed_at, shop.verified_at = "approved", "active", 2, datetime.now(UTC), datetime.now(UTC)`, id]);
  const base = `${BASE}/am/seller/${id}`;
  const kept = () => shop.evaluate(() => localStorage.getItem('markx_draft'));
  const listings = async () => (await call('GET', `/api/v1/seller/${id}/listings?lang=am`)).body;

  // 1. Its first page.
  const f = am.firstSteps;
  const box = shop.getByRole('region', { name: f.title });
  const steps = async () => box.getByRole('listitem').evaluateAll((items) => items.map((item) => item.textContent.replace(/\s+/g, ' ')));
  await shop.goto(base, { waitUntil: 'networkidle' });
  const first = await steps();
  expect(first.length >= 3 && first.every((step) => step.includes(f.isOpen)), `the first steps: ${JSON.stringify(first)}`);
  await accessible(shop, 'the first steps (am)');
  await shot(shop, 'first-steps-am');
  console.log(`1 a shop that was just approved sees ${first.length} first steps, none done`);

  // 2. The form in Amharic, and the photos.
  await box.getByRole('link', { name: f.product }).tap();
  await shop.waitForURL(`${base}/listings/new`);
  await shop.getByRole('heading', { name: l.new, level: 1 }).waitFor();
  const title = shop.locator('input[name=title_am]');
  await title.waitFor();
  expect(await shop.locator('input[name=title_en]').isVisible() === false, 'the English words are not folded away');
  expect(await title.getAttribute('required') !== null && await shop.locator('input[name=title_en]').getAttribute('required') === null, 'which title is needed');
  await accessible(shop, 'a new product, empty (am)');
  const photos = shop.locator('ol', { has: shop.locator('img[src^="blob:"]') }).getByRole('listitem');
  const chosen = (n) => shop.waitForFunction((count) => document.querySelectorAll('ol img[src^="blob:"]').length === count, n);
  await shop.setInputFiles('input[name=photos]', [black, grey]);
  await chosen(2);
  await shop.setInputFiles('input[name=photos]', blue); // one more from the camera is added
  await chosen(3);
  await shop.getByText(say(l.photosChosen, { count: 3, max: (await call('GET', '/api/v1/help')).body.photos_at_most })).waitFor();
  const sources = () => photos.locator('img').evaluateAll((all) => all.map((one) => one.src));
  const [one, two, three] = await sources();
  // By the keyboard: the third becomes the first; what it did is read out where the keyboard is.
  const makeFirst = photos.nth(2).getByRole('button', { name: l.photoMakeFirst });
  await makeFirst.focus();
  await shop.keyboard.press('Enter');
  expect(same(await sources(), [three, one, two]), 'the third photo is not the first');
  expect(await shop.evaluate(() => document.activeElement?.getAttribute('role') === 'status' && document.activeElement.textContent) === l.photoFirstDone, 'what the button did is not said');
  await photos.nth(2).getByRole('button', { name: l.photoOut }).tap();
  expect(same(await sources(), [three, one]), 'the photo was not taken out');
  await accessible(shop, 'a new product with its photos (am)');
  console.log('2 the form asks in Amharic; three photos show at once, the last is made the first with the keyboard, one is taken out');

  // 3. What was typed is there again after the phone has thrown the page away.
  const fill = async (name, price, quantity) => {
    if (name) await title.fill(name);
    if (price) await shop.locator('input[name=price]').fill(price);
    if (quantity) await shop.locator('input[name=quantity]').fill(quantity);
  };
  await fill(NAMES[0], '2450', '3');
  await shop.locator('textarea[name=description_am]').fill(WORDS);
  await shop.locator('select[name=category_id]').selectOption({ index: 3 });
  await shop.locator('select[name=condition]').selectOption('new');
  await shop.locator('input[name=handmade]').check();
  await shop.locator('input[name=rider]').check();
  await shop.locator('input[name=warranty_months]').fill('6');
  await shop.locator('input[name=banned]').check();
  const category = await shop.locator('select[name=category_id]').inputValue();
  await shot(shop, 'form-am');
  await shop.reload({ waitUntil: 'networkidle' });
  await shop.getByText(l.draftBack).waitFor();
  await shop.waitForFunction((words) => { const at = [...document.querySelectorAll('main p')].find((line) => line.textContent === words)?.getBoundingClientRect(); return at && at.top >= 0 && at.bottom <= window.innerHeight; }, l.draftBack);
  const inForm = () => shop.evaluate(() => Object.fromEntries([...document.querySelectorAll('main form [name]')].filter((field) => field.type !== 'radio' || field.checked).map((field) => [field.name, field.type === 'checkbox' ? field.checked : field.value])));
  const COPIED = { title_am: NAMES[0], description_am: WORDS, category_id: category, condition: 'new', handmade: true, price: '2450', sold: 'stock', collection: true, rider: true, courier: false, warranty_months: '6', title_en: '', description_en: '' };
  const has = (form, wanted, label) => Object.entries(wanted).forEach(([name, value]) => expect(form[name] === value, `${label}: ${name} is ${JSON.stringify(form[name])}, not ${JSON.stringify(value)}`));
  has(await inForm(), { ...COPIED, price: '2450', quantity: '3', banned: false, photos: '' }, 'after the page came back');
  expect(await photos.count() === 0, 'photos that are not there');
  await accessible(shop, 'what was typed is there again (am)');
  await shot(shop, 'draft-am');
  console.log('3 the page went away: words and numbers stand there again, the photos and the yes to the list are asked for anew');

  // 4. Published; then the next from it, and the next from that.
  const publish = async () => {
    await shop.locator('input[name=banned]').check();
    await shop.getByRole('button', { name: l.publish }).tap();
  };
  const isLive = async () => {
    await shop.waitForURL(/\/listings\/[0-9a-f-]{36}\?created=/, { timeout: 30_000 });
    await shop.getByRole('link', { name: l.another }).waitFor();
    return shop.url().match(/listings\/([0-9a-f-]{36})/)[1];
  };
  await shop.setInputFiles('input[name=photos]', [grey, black]);
  await chosen(2);
  await photos.nth(1).getByRole('button', { name: l.photoMakeFirst }).tap();
  await publish();
  const made = [await isLive()];
  await shop.getByText(l.published).waitFor();
  expect(await kept() === null, 'what was typed is still kept after publishing');
  await shop.getByRole('link', { name: l.addNext }).waitFor();
  await accessible(shop, 'published, and what next (am)');
  await shot(shop, 'published-am');

  await shop.getByRole('link', { name: l.another }).tap();
  await shop.waitForURL(`${base}/listings/new?like=${made[0]}`);
  await shop.getByText(say(l.likeLead, { title: NAMES[0] })).waitFor();
  has(await inForm(), { ...COPIED, quantity: '', banned: false, photos: '' }, 'another like the first');
  await accessible(shop, 'another like this one (am)');
  await shot(shop, 'another-am');
  await fill(NAMES[1], null, '2');
  await shop.setInputFiles('input[name=photos]', brown);
  await chosen(1);
  await publish();
  made.push(await isLive());

  // From "My listings", and the page goes before MarkX's answer comes.
  await shop.goto(`${base}/listings`, { waitUntil: 'networkidle' });
  await accessible(shop, 'my listings (am)');
  await fits(shop, 'my listings (am)');
  await shot(shop, 'listings-am');
  // TEMPORARY (D-168): this moment many times over, with a note of what the phone keeps and asks.
  {
    const { spawnSync } = await import('node:child_process');
    const room = () => spawnSync('uv', ['run', 'python', '-c', 'from sqlalchemy import text\nfrom markx.core.db import session_scope\nwith session_scope() as db: db.execute(text("delete from rate_limit_counters where bucket like \'listing-create%\' or bucket like \'image-upload%\'"))'], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
    const state = await shop.context().storageState(); const end = Date.now() + 20 * 60_000; let tried = 0, missed = 0; const count = {};
    const one = async (who) => {
      const page = await (await browser.newContext({ ...PHONE, storageState: state })).newPage(); let notes = [];
      const about = (u) => /listings/.test(u) || /_next/.test(u);
      page.on('request', (r) => { if (/listings/.test(r.url())) notes.push([r.method(), r.url().slice(-60), Date.now() % 100000]); });
      page.on('requestfailed', (r) => { if (about(r.url())) notes.push(['FAILED', r.url().slice(-60), r.failure()?.errorText]); });
      page.on('response', (r) => { if (/idempotency_key/.test(r.url())) notes.push(['answer', r.status()]); });
      page.on('console', (m) => { if (m.type() === 'error') notes.push(['console', m.text().slice(0, 200)]); }); page.on('pageerror', (e) => notes.push(['pageerror', String(e).slice(0, 300)]));
      await page.addInitScript(() => { window.atStart = localStorage.getItem('markx_draft')?.slice(0, 160) ?? null; });
      while (Date.now() < end) {
        const n = tried += 1; if (n % 25 === 0) room();
        await page.goto(`${base}/listings/${made[1]}?created=1`); await page.evaluate(() => localStorage.removeItem('markx_draft'));
        await page.getByRole('link', { name: l.another }).first().tap(); await page.waitForURL(`${base}/listings/new?like=${made[1]}`);
        const title = `${NAMES[2]} ${who} ${n}`; await page.locator('input[name=title_am]').or(page.locator('input[name=title]')).first().waitFor({ timeout: 2000 }).catch(() => {});
        await page.locator('input[name=title_am]').fill(title); await page.locator('input[name=price]').fill('2600'); await page.locator('input[name=quantity]').fill('1');
        await page.setInputFiles('input[name=photos]', red); await page.waitForFunction(() => document.querySelectorAll('ol img[src^="blob:"]').length === 1);
        let got; const answered = new Promise((done) => { got = done; }); const at = `**/api/v1/seller/${id}/listings?lang=am`; notes = []; let status = 0;
        await page.route(at, async (route) => { status = (await route.fetch()).status(); got(); });
        await page.locator('input[name=banned]').check(); await page.getByRole('button', { name: l.publish }).tap(); await answered; notes.push(['GOTO', status]);
        await page.goto(`${base}/listings/new?like=${made[1]}`); if (who === 'a') await page.unroute(at);
        const ok = await page.getByText(say(l.arrivedLate, { title })).waitFor({ timeout: 8000 }).then(() => true, () => false); if (who !== 'a') await page.unroute(at); count[who] = [(count[who]?.[0] ?? 0) + 1, (count[who]?.[1] ?? 0) + (ok ? 0 : 1)];
        if (!ok) { missed += 1; console.log('MISSED', who, n, JSON.stringify(notes), JSON.stringify(await page.evaluate(() => [window.atStart, localStorage.getItem('markx_draft')?.slice(0, 200), document.querySelector('main').innerText.slice(0, 200), document.readyState, Date.now()]))); }
      }
    };
    room(); await Promise.all(['a', 'b', 'c'].map(one)); console.log('LOOP', JSON.stringify({ tried, missed, count })); room();
    throw new Error('TEMPORARY: the loop is over');
  }
  await shop.getByRole('link', { name: l.another }).filter({ hasText: NAMES[1] }).tap();
  await shop.waitForURL(`${base}/listings/new?like=${made[1]}`);
  await fill(NAMES[2], '2600', '1');
  await shop.setInputFiles('input[name=photos]', red);
  await chosen(1);
  let arrived;
  const answered = new Promise((done) => { arrived = done; });
  await shop.route(`**/api/v1/seller/${id}/listings?lang=am`, async (route) => {
    await route.fetch(); // it reaches MarkX; the answer never reaches the phone
    arrived();
  });
  await publish();
  await answered;
  await shop.goto(`${base}/listings/new?like=${made[1]}`);
  // Only now: a request that is still held would go out a second time.
  await shop.unroute(`**/api/v1/seller/${id}/listings?lang=am`);
  // It is there, says the page; and it is the shop that opens it.
  await shop.getByText(say(l.arrivedLate, { title: NAMES[2] })).waitFor();
  await accessible(shop, 'what was sent had arrived (am)');
  await shop.getByRole('link', { name: l.arrivedOpen }).tap();
  made.push(await isLive());
  await shop.getByText(l.arrivedBefore).waitFor();
  const mine = await listings();
  expect(same(mine.map((row) => row.title), NAMES.toReversed()), `the shop's products: ${JSON.stringify(mine.map((row) => row.title))}`);
  expect(await kept() === null, 'what was typed is still kept after it had arrived');
  // The corners: a phone that goes away at the worst moment, and "Try again".
  const lists = `**/api/v1/seller/${id}/listings?lang=am`;
  const count = async () => (await listings()).length;
  const ready = async (path) => {
    await shop.goto(`${base}/listings/${path}`, { waitUntil: 'networkidle' });
    await shop.getByRole('heading', { name: l.new, level: 1 }).waitFor();
  };
  // A name in Latin letters: the next one has its own name in both languages, not the old one.
  await ready(`new?like=${made[0]}`);
  await fill(`Samsung Galaxy A15 ${RUN}`, '9000', '1');
  await shop.setInputFiles('input[name=photos]', grey);
  await chosen(1);
  // "Done" without the rest of the answer is an answer that was lost: nothing is sent twice.
  await shop.route(lists, async (route) => { const answer = await route.fetch(); await route.fulfill({ status: answer.status(), body: '' }); }, { times: 1 });
  await publish();
  const again = shop.locator('main form [data-retry]');
  await again.waitFor();
  expect(await count() === 4, 'the fourth product has not arrived');
  // While more photos are being read, "Try again" waits as "Publish" does.
  await shop.evaluate(() => { const real = window.createImageBitmap; window.createImageBitmap = async (...all) => { await new Promise((done) => setTimeout(done, 1200)); return real(...all); }; });
  await shop.setInputFiles('input[name=photos]', [blue, brown]);
  await shop.getByText(l.photosReading).waitFor();
  expect(await again.isDisabled() && await shop.getByRole('button', { name: l.publish }).isDisabled(), 'it can be sent while photos are still being read');
  await chosen(3);
  await until(async () => !(await again.isDisabled()), '"Try again" stays switched off');
  await again.tap();
  const latin = await isLive();
  await shop.getByText(l.arrivedBefore).waitFor();
  expect(await count() === 4, 'the fourth product was sent twice');
  await shop.getByRole('link', { name: l.another }).tap();
  await shop.waitForURL(`${base}/listings/new?like=${latin}`);
  expect((await inForm()).title_am === `Samsung Galaxy A15 ${RUN}` && await shop.locator('input[name=title_en]').isVisible() === false, 'the old name stands in the folded field');
  await fill(`Samsung Galaxy A25 ${RUN}`, null, '1');
  await shop.setInputFiles('input[name=photos]', grey);
  await chosen(1);
  // Its answer is lost with the page. The shop corrects the price before it goes out again:
  // MarkX knows the form, makes no second product, and asks.
  const loses = async () => {
    let reached;
    const sent = new Promise((done) => { reached = done; });
    await shop.route(lists, async (route) => { await route.fetch(); reached(); }, { times: 1 });
    await publish();
    await sent;
  };
  await loses();
  await shop.goto(`${base}/listings/new?like=${latin}`);
  await shop.getByText(say(l.arrivedLate, { title: `Samsung Galaxy A25 ${RUN}` })).waitFor();
  await fill(null, '9500');
  await shop.setInputFiles('input[name=photos]', grey);
  await chosen(1);
  await publish();
  const asks = shop.getByRole('alert').filter({ hasText: say(l.arrivedOther, { title: `Samsung Galaxy A25 ${RUN}` }) });
  await asks.waitFor();
  expect(await count() === 5, 'the fifth product was sent twice');
  expect((await inForm()).price === '9500' && await photos.count() === 1, 'what stood in the form is gone');
  await accessible(shop, 'asked before another one goes out (am)');
  const second = (await asks.getByRole('link', { name: l.arrivedOpen }).getAttribute('href')).split('/').at(-1);
  const both = (await call('GET', `/api/v1/seller/${id}/listings/${second}?lang=en`)).body;
  expect(both.title_en === `Samsung Galaxy A25 ${RUN}` && both.title_am === both.title_en && both.slug === `samsung-galaxy-a25-${RUN}`, `its names: ${both.title_en}, ${both.title_am}, ${both.slug}`);
  // The next one is lost in the same way; the shop writes another over its words and sends that
  // before MarkX has said anything: it is not thrown away, and it goes out as its own.
  await ready(`new?like=${second}`);
  await fill(`Samsung Galaxy A35 ${RUN}`, null, '1');
  await shop.setInputFiles('input[name=photos]', grey);
  await chosen(1);
  await loses();
  await shop.route(`**/api/v1/seller/${id}/listings?lang=am&idempotency_key=*`, (route) => route.fulfill({ status: 503, body: '' }), { times: 1 });
  await shop.goto(`${base}/listings/new`);
  await shop.getByText(l.draftBack).waitFor();
  await fill(`ሌላ ምርት ${RUN}`);
  await shop.setInputFiles('input[name=photos]', blue);
  await chosen(1);
  await publish();
  await shop.getByRole('alert').filter({ hasText: say(l.arrivedOther, { title: `Samsung Galaxy A35 ${RUN}` }) }).waitFor();
  expect((await inForm()).title_am === `ሌላ ምርት ${RUN}` && (await kept()).includes(`ሌላ ምርት ${RUN}`), 'the next product was thrown away');
  await publish();
  await isLive();
  expect(same((await listings()).slice(0, 2).map((row) => row.title), [`ሌላ ምርት ${RUN}`, `Samsung Galaxy A35 ${RUN}`]), 'the next product, and the one before it, once each');

  // What arrived is opened while the next one stands in the form already: that one stays.
  await ready(`new?like=${second}`);
  await fill(`Samsung Galaxy A45 ${RUN}`, null, '1');
  await shop.setInputFiles('input[name=photos]', grey);
  await chosen(1);
  await loses();
  await shop.goto(`${base}/listings/new`);
  await shop.getByText(say(l.arrivedLate, { title: `Samsung Galaxy A45 ${RUN}` })).waitFor();
  await fill(`የሚቀጥለው ${RUN}`);
  await shop.getByRole('link', { name: l.arrivedOpen }).tap();
  await isLive();
  await ready('new');
  await shop.getByText(l.draftBack).waitFor();
  expect((await inForm()).title_am === `የሚቀጥለው ${RUN}`, 'opening what arrived threw the next product away');
  await shop.getByRole('button', { name: l.draftDrop }).tap();
  expect(await kept() === null, 'an empty form keeps the old words');

  // English is added to a product in Amharic only, on the English page: both names stay.
  await shop.goto(`${BASE}/en/seller/${id}/listings/${made[1]}`, { waitUntil: 'networkidle' });
  expect(await shop.locator('input[name=title_en]').inputValue() === NAMES[1], 'the one name does not stand in the first field');
  await shop.locator('input[name=title_en]').fill('Brown leather bag');
  await shop.locator('form', { has: shop.locator('input[name=title_en]') }).getByRole('button', { name: words.en.listings.save, exact: true }).tap();
  await shop.getByText(words.en.listings.saved, { exact: true }).waitFor();
  // Now that the two differ, both names stand in sight.
  await shop.locator('input[name=title_am]').waitFor();
  expect(await shop.locator('input[name=title_am]').inputValue() === NAMES[1], 'the Amharic name is not in sight beside the English one');
  const named = (await call('GET', `/api/v1/seller/${id}/listings/${made[1]}?lang=en`)).body;
  expect(named.title_en === 'Brown leather bag' && named.title_am === NAMES[1] && named.description_am === WORDS && named.description_en === WORDS, `adding English: ${named.title_en}, ${named.title_am}`);

  // These leave again, so that the shop has the three it came for.
  for (const one of [latin, second, ...(await listings()).filter((row) => /A35|A45|ሌላ ምርት/.test(row.title)).map((row) => row.product_id)]) expect((await call('POST', `/api/v1/seller/${id}/listings/${one}/end`)).status === 200, 'ending a product');

  console.log('4 three products, the second and the third made from the one before; one whose answer was lost was found, not sent twice');

  // 5. What buyers see.
  python(['-m', 'markx.worker', '--once']);
  const buyer = await (await browser.newContext(PHONE)).newPage();
  watch(buyer, 'a buyer');
  for (const lang of ['am', 'en']) {
    await buyer.goto(`${BASE}/${lang}/search?q=${encodeURIComponent(NAMES[0])}`, { waitUntil: 'networkidle' });
    await main(buyer).getByRole('link', { name: NAMES[0] }).first().tap();
    await buyer.waitForURL(/\/p\/p-[a-z0-9]{7}/);
    const heading = buyer.getByRole('heading', { name: NAMES[0], level: 1 });
    await heading.waitFor();
    expect(await heading.getAttribute('lang') === (lang === 'en' ? 'am' : null), `the name's language on the ${lang} page`);
    expect(await buyer.getByText(WORDS).first().getAttribute('lang') === (lang === 'en' ? 'am' : null), `the words' language on the ${lang} page`);
    await accessible(buyer, `a product in Amharic only (${lang})`);
    await shot(buyer, `product-${lang}`);
  }
  // So do the suggestions of the search box (D-150).
  for (const lang of ['am', 'en']) {
    await buyer.goto(`${BASE}/${lang}`, { waitUntil: 'networkidle' });
    await buyer.locator('#q').fill(NAMES[0]);
    const suggested = buyer.locator('#q-suggestions a').filter({ hasText: NAMES[0] }).first();
    await suggested.waitFor();
    expect(await suggested.getAttribute('lang') === (lang === 'en' ? 'am' : null), `a suggestion's language on the ${lang} page`);
  }
  const shown = mine.find((row) => row.title === NAMES[0]);
  const after = (await listings()).find((row) => row.title === NAMES[0]);
  expect(shown.slug === after.slug && after.shown_to_buyers, 'the first product is not shown');
  const middle = await buyer.evaluate(async (url) => {
    const picture = new Image();
    picture.crossOrigin = 'anonymous';
    picture.src = url;
    await picture.decode();
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = 1;
    const c = canvas.getContext('2d');
    c.drawImage(picture, picture.naturalWidth * 0.3, picture.naturalHeight * 0.72, 4, 4, 0, 0, 1, 1);
    return c.getImageData(0, 0, 1, 1).data[0];
  }, new URL(after.thumb_url, BASE).href);
  expect(middle < 70, `the photo in lists is not the one that was made the first (${middle})`);
  console.log('5 buyers find it by its Amharic name on both sites; its address is short, and the page says which language the words are in');

  // 6. The other steps, ticked by what is done.
  const s = am.seller;
  await shop.goto(base, { waitUntil: 'networkidle' });
  expect((await steps())[0].includes(f.isDone), 'the first product is not ticked');
  await box.getByRole('link', { name: f.shop }).tap();
  await shop.waitForURL(`${base}/store`);
  await shop.getByRole('button', { name: s.logoUpload }).waitFor();
  await shop.setInputFiles('input[type=file]', brown);
  await shop.getByRole('button', { name: s.logoUpload }).tap();
  await until(async () => (await call('GET', `/api/v1/seller/${id}/store`)).body.logo_url !== null, 'the shop\'s picture');
  await shop.locator('input[name=working_hours]').fill('ሰኞ–ቅዳሜ፣ ከ2:30 እስከ 12:00');
  await shop.locator('form', { has: shop.locator('input[name=working_hours]') }).locator('button[type=submit]').tap();
  await until(async () => (await call('GET', `/api/v1/seller/${id}/store`)).body.working_hours !== '', 'the working hours');
  await shop.goto(base, { waitUntil: 'networkidle' });
  expect((await steps())[1].includes(f.isDone), 'the shop\'s picture and hours are not ticked');
  await shot(shop, 'first-steps-half-am');
  await box.getByRole('link', { name: f.sign }).tap();
  await shop.waitForURL(`${base}/store#share-store`);
  // The shop's link alone is no sign.
  await shop.evaluate(() => document.addEventListener('click', (event) => { if (event.target.closest('a[href^="https://t.me"]')) event.preventDefault(); }));
  await shop.getByRole('link', { name: am.share.telegram }).tap();
  await shop.waitForTimeout(700);
  expect((await call('GET', `/api/v1/seller/${id}/first-steps`)).body.some((step) => step.key === 'sign' && !step.done), 'sending the link alone ticked the sign');
  await shop.getByRole('link', { name: am.share.qrDownload }).tap();
  const left = async () => (await call('GET', `/api/v1/seller/${id}/first-steps`)).body.filter((step) => !step.done).map((step) => step.key);
  await until(async () => !(await left()).includes('sign'), 'the sign is not ticked');
  await shop.goto(base, { waitUntil: 'networkidle' });
  if ((await left()).length) {
    // Where this server has Telegram, that step is left: the shop closes the box.
    await box.getByRole('button', { name: f.close }).tap();
  }
  await box.waitFor({ state: 'detached' });
  await shop.reload({ waitUntil: 'networkidle' });
  expect(await box.count() === 0, 'the box came back');
  expect(s.quickTitle && await shop.getByRole('heading', { name: s.quickTitle }).count() === 1, 'the Seller centre itself');
  console.log('6 each step is ticked by what is done; then the box goes and stays away');

  // 7. What is never kept: nothing typed while the file of a published product still goes up.
  await ready('new');
  await shop.locator('input[name=selling][value=digital]').check();
  await fill(`የጥለት ፋይል ${RUN}`, '120');
  await shop.locator('textarea[name=description_am]').fill(WORDS);
  await shop.locator('select[name=category_id]').selectOption({ index: 3 });
  await shop.setInputFiles('input[name=digital_file]', { name: 'pattern.png', mimeType: 'image/png', buffer: await studio.screenshot() });
  await shop.setInputFiles('input[name=photos]', blue);
  await chosen(1);
  let going;
  const uploading = new Promise((done) => { going = done; });
  await shop.route('**/digital-file?lang=am', async (route) => { going(); await new Promise((done) => setTimeout(done, 1500)); await route.continue(); }, { times: 1 });
  await publish();
  await uploading;
  await title.pressSequentially('ሀ');
  await isLive();
  expect(await kept() === null, 'what was typed after publishing is kept');
  await ready('new');
  await shop.locator('input[name=selling][value=digital]').check();
  await title.fill('የሙከራ ፋይል');
  await shop.locator('input[name=digital_kind][value=link]').check();
  await shop.locator('input[name=digital_link]').fill('https://private.example/secret');
  await shop.locator('input[name=price]').fill('99');
  expect((await kept()).includes('የሙከራ ፋይል') && (await kept()).includes('"link"') && !(await kept()).includes('private.example'), `what is kept: ${await kept()}`);
  // Signed out in another tab, with this form still open: nothing is kept any more.
  const other = await shop.context().newPage();
  watch(other, 'the shop, a second tab');
  await other.goto(`${BASE}/am/account`, { waitUntil: 'networkidle' });
  await main(other).getByRole('button', { name: am.auth.signOut, exact: true }).first().tap();
  await other.waitForURL((url) => !url.pathname.includes('/account'));
  expect(await kept() === null, 'something is kept after signing out');
  await title.pressSequentially('ሀ');
  expect(await kept() === null, 'what is typed after signing out is kept again');
  console.log('7 the private link is never kept, and nothing is after signing out');
  nothingElseWentWrong([['the shop', 503]]);
} finally {
  await browser.close();
}

async function until(ready, what) {
  for (let i = 0; i < 40; i += 1) {
    if (await ready()) return;
    await new Promise((done) => setTimeout(done, 250));
  }
  throw new Error(what);
}
