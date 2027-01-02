// A buyer may order what the shop has (D-215), on a 360-pixel phone in a real browser against a running API
// (8000) and web app (3000) filled by scripts/seed_demo.py (DEMO data). The API needs the test-only values of
// `telegram-connection`, and so does this one: it plays Telegram. Nothing leaves this machine:
//
//   MARKX_TELEGRAM_WEBHOOK_SECRET=… node e2e/what-the-shop-has.mjs [screenshot-folder]
//
// 1. A shop sells coffee by the kilo: the form asks what it sells by, its own page and its list say "a kilo",
//    and it says for how many one order may ask at most.
// 2. Somebody without an account types 12: the page says before anything else is typed that it is more than
//    somebody may order whose number nobody has confirmed, and one press in Telegram changes that.
// 3. The cart takes the number as it is typed, says how many one order may take, and how many there are; the
//    order goes through, and the cart was never touched by all this.
// 4. The buyer, the shop and a problem read "12 kilos", and nobody "12 pieces".
// 5. One order is open, with a number that nobody has confirmed: the next product says so at once.
import { spawnSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { createRequire } from 'node:module';

import { messages } from './name.mjs';
import { accessible, BASE, caller, expect, fits, letters, main, nothingElseWentWrong, PHONE, SHOPS, signIn, watch, weigh, weightOf } from './phone.mjs';
import { choosePlace } from './place.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const API = process.env.MARKX_API_ORIGIN || 'http://127.0.0.1:8000';
const SECRET = process.env.MARKX_TELEGRAM_WEBHOOK_SECRET;
expect(SECRET, 'set MARKX_TELEGRAM_WEBHOOK_SECRET to the test-only value the API was started with');
const shots = process.argv[2];
const WORDS = { en: messages('en'), am: messages('am') };
const LANGS = ['am', 'en'];
const fill = (text, values) => text.replace(/\{(\w+)\}/g, (_, key) => values[key]);
const RUN = `${randomInt(1e5, 1e6)}`;
const TITLE = { en: `Yirgacheffe coffee ${RUN}`, am: `የይርጋጨፌ ቡና ${RUN}` };
const BIRR = { en: 'ETB 900 a kilo', am: 'በኪሎ 900 ብር' };
const kilos = (count, lang) => `${count} ${WORDS[lang].units[count === 1 ? 'kilo_one' : 'kilo_many']}`;
let updateId = randomInt(1_000_000_000);
async function bot(telegram, message) {
  const from = { id: telegram, is_bot: false, first_name: 'Journey', language_code: 'en' };
  const answer = await fetch(`${API}/api/v1/telegram/webhook`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Telegram-Bot-Api-Secret-Token': SECRET }, body: JSON.stringify({ update_id: ++updateId, message: { message_id: 1, date: Math.floor(Date.now() / 1000), from, chat: { id: telegram, type: 'private' }, ...message } }) });
  expect(answer.status === 200, `the webhook answered ${answer.status}`);
  return answer.json();
}

const browser = await chromium.launch();
const open = async (who) => {
  const page = await (await browser.newContext({ ...PHONE, ...(shots ? { deviceScaleFactor: 2 } : {}) })).newPage();
  page.setDefaultTimeout(15_000);
  watch(page, who);
  return page;
};
const done = async (answer, what) => {
  const { status, body } = await answer;
  expect(status >= 200 && status < 300, `${what}: ${status} ${JSON.stringify(body)}`);
  return body;
};
const look = async (page, name, lang, part) => {
  await accessible(page, `${name} (${lang})`);
  await fits(page, `${name} (${lang})`);
  await letters(page, 2);
  await fits(page, `${name} (${lang}), letters twice as large`);
  await letters(page, 1);
  if (!shots) return;
  for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
    await page.setViewportSize(size);
    if (part) await part.evaluate((element) => element.scrollIntoView({ block: 'center' }));
    await page.waitForTimeout(300);
    await page.screenshot({ path: `${shots}/what-the-shop-has-${name}-${device}-${lang}.png` });
  }
};
const reads = async (part, words, what) => {
  const text = (await part.innerText()).replaceAll('\u00a0', ' ');
  expect(text.includes(words), `${what}: “${words}” is not there, but ${text.slice(0, 500)}`);
  return text;
};
function work() {
  const worker = spawnSync('uv', ['run', '--no-sync', 'python', '-m', 'markx.worker', '--once'], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(worker.status === 0, `the worker pass failed: ${`${worker.stdout}${worker.stderr}`.slice(-600)}`);
}

// 1. The shop.
const shop = await open('shop');
await shop.goto(`${BASE}/en/sign-in`);
await signIn(shop, SHOPS['merkato-mobile']);
await shop.waitForURL((url) => !url.pathname.includes('sign-in'));
const asShop = caller(shop);
const sellerId = (await asShop('GET', '/api/v1/me')).body.sellers.find((one) => one.store_slug === 'merkato-mobile').seller_id;
const seller = `/seller/${sellerId}`;
await shop.goto(`${BASE}/en${seller}/listings/new`);
const l = WORDS.en.listings;
const photo = Buffer.from(await shop.evaluate(async () => {
  const canvas = Object.assign(document.createElement('canvas'), { width: 400, height: 400 });
  const pen = canvas.getContext('2d');
  pen.fillStyle = '#fff'; pen.fillRect(0, 0, 400, 400);
  pen.fillStyle = '#5b3a1e'; pen.beginPath(); pen.ellipse(200, 200, 110, 140, 0.5, 0, 7); pen.fill();
  return [...new Uint8Array(await (await new Promise((go) => { canvas.toBlob(go, 'image/png'); })).arrayBuffer())];
}));
await shop.getByLabel('Title', { exact: true }).fill(TITLE.en);
await shop.locator('select[name=category_id]').selectOption({ index: 3 });
await shop.getByLabel('Description', { exact: true }).fill('Washed, from this year.');
await shop.getByLabel(l.price).fill('900');
expect(await shop.getByLabel(l.soldBy).inputValue() === 'piece', 'the form does not begin with the piece');
await shop.getByLabel(l.soldBy).selectOption('kilo');
await shop.getByLabel(l.quantity).fill('40');
for (const lang of LANGS) {
  await shop.goto(`${BASE}/${lang}${seller}/listings/new`);
  await shop.getByText(WORDS[lang].listings.draftBack).waitFor();
  const by = shop.locator('select[name=unit]');
  expect(await by.inputValue() === 'kilo', `the draft lost what it sells by (${lang})`);
  await look(shop, 'form', lang, by);
}
await shop.setInputFiles('input[name=photos]', { name: 'coffee.png', mimeType: 'image/png', buffer: photo });
await shop.locator('input[name=banned]').check();
await shop.getByRole('button', { name: l.publish }).tap();
await shop.waitForURL(/\/listings\/[0-9a-f-]{36}\?created=1$/, { timeout: 30_000 });
const productId = shop.url().match(/listings\/([0-9a-f-]{36})/)[1];
work();
const listed = await done(asShop('GET', `/api/v1${seller}/listings/${productId}`), 'the product');
for (const lang of LANGS) {
  await shop.goto(`${BASE}/${lang}${seller}/listings/${productId}`, { waitUntil: 'networkidle' });
  const text = await reads(main(shop), BIRR[lang], `the shop's page (${lang})`);
  expect(text.includes(kilos(40, lang)), `the shop's page does not say how many kilos (${lang})`);
  await look(shop, 'listing', lang);
}
// At most 15 in one order.
for (const lang of LANGS) {
  const s = WORDS[lang].seller;
  await shop.goto(`${BASE}/${lang}${seller}/offers`, { waitUntil: 'networkidle' });
  const row = main(shop).locator('li', { hasText: TITLE.en }).first();
  await reads(row, kilos(40, lang), `the shop's list (${lang})`);
  const most = row.locator('[data-most]');
  await most.locator('summary').tap();
  await most.getByLabel(s.most).fill(lang === 'am' ? '8' : '15');
  await most.getByRole('button', { name: s.save }).tap();
  await row.getByText(s.saved).waitFor();
  await row.getByText(fill(s.mostNow, { count: kilos(lang === 'am' ? 8 : 15, lang) })).waitFor();
  await look(shop, 'offers', lang, row);
}
const priced = await done(asShop('PATCH', `/api/v1${seller}/offers/${listed.offer_id}`, { price_santim: 90_000 }), 'the price alone');
expect(priced.most_per_order === 15, 'a new price took away how many one order may take');
console.log('1 a shop sells by the kilo, and says how many one order may take');

// 2. A buyer without an account.
const place = `/p/${listed.slug}`;
let guest;
let phone;
for (const lang of LANGS) {
  const t = WORDS[lang];
  const telegram = 850_000_000 + randomInt(1e7);
  phone = `09${lang === 'am' ? 33 : 44}${RUN}`;
  guest = await open('guest');
  await guest.goto(`${BASE}/${lang}${place}`, { waitUntil: 'networkidle' });
  const part = main(guest);
  await reads(part, BIRR[lang], `the product (${lang})`);
  await reads(part, fill(t.product.mostPerOrder, { count: kilos(15, lang) }), `the product (${lang})`);
  const many = part.locator('[data-quantity]').first();
  const typed = many.locator('input');
  await many.getByRole('button', { name: t.cart.more, exact: true }).tap();
  expect(await typed.inputValue() === '2', 'one more is not two');
  expect(await guest.locator('[data-room]').count() === 0, 'two kilos are too many');
  await typed.fill('12');
  await typed.press('Enter');
  const room = guest.locator('[data-room]');
  await room.waitFor();
  const way = room.locator('[data-confirm-number]');
  const link = way.getByRole('link');
  await link.waitFor();
  await look(guest, 'product-limit', lang, room);
  // Telegram, played.
  const beside = guest.context().waitForEvent('page');
  const start = new URL(await link.getAttribute('href')).searchParams.get('start');
  await way.locator('a').evaluate((a) => { a.removeAttribute('href'); a.click(); });
  void beside.catch(() => undefined);
  await bot(telegram, { text: `/start ${start}` });
  await bot(telegram, { contact: { phone_number: `+251${phone.slice(1)}`, first_name: 'Journey', user_id: telegram } });
  await room.getByText(phone.slice(-4)).waitFor();
  expect(await way.count() === 0, 'the button stays after the number is confirmed');
  await look(guest, 'product-confirmed', lang, room);
  await part.getByRole('button', { name: t.product.addToCart }).first().tap();
  await part.getByText(t.product.added).first().waitFor();
}
console.log('2 twelve kilos: said before anything is typed, and one press in Telegram lets them through');

// 3. The cart, and the order.
for (const lang of LANGS) {
  const t = WORDS[lang];
  await guest.goto(`${BASE}/${lang}/cart`, { waitUntil: 'networkidle' });
  const line = main(guest).locator('li', { hasText: TITLE.en });
  const typed = line.locator('[data-quantity] input');
  await reads(line, BIRR[lang], `the cart (${lang})`);
  expect(await typed.inputValue() === '12', 'the cart has another number');
  await typed.fill('16');
  await typed.press('Enter');
  await line.getByText(fill(t.cart.problem_most, { count: kilos(15, lang) })).waitFor();
  await look(guest, 'cart-most', lang, line);
  await typed.fill('50');
  await typed.press('Enter');
  await line.getByText(fill(t.cart.problem_only, { count: kilos(40, lang) })).waitFor();
  await typed.fill('no number');
  await typed.press('Enter');
  expect(await typed.inputValue() === '50', 'what is no number is kept');
  await typed.fill('12');
  await typed.press('Enter');
  await main(guest).getByRole('link', { name: t.cart.checkout }).waitFor();
  await look(guest, 'cart', lang, line);
}
const t = WORDS.en;
const area = (await done(caller(guest)('GET', '/api/v1/delivery/zones'), 'the areas')).find((zone) => zone.areas.length).areas[0];
const checkout = main(guest);
// In Amharic up to the last step, and in English it is ordered.
for (const lang of ['am', 'en']) {
  const c = WORDS[lang].checkout;
  await guest.goto(`${BASE}/${lang}/checkout/guest`, { waitUntil: 'networkidle' });
  await checkout.getByText(phone.slice(-4)).first().waitFor();
  await checkout.locator('input[name=recipient]').fill(`Demo Guest ${RUN}`);
  await checkout.locator('input[name=phone]').fill(phone);
  await choosePlace(checkout, area.name_en);
  await checkout.locator('input[name=landmark]').fill('The demo gate');
  await checkout.getByRole('button', { name: c.review, exact: true }).tap();
  const send = checkout.getByRole('button', { name: new RegExp(`^${c.place}`) });
  await send.waitFor();
  await reads(checkout, `${kilos(12, lang)} ${TITLE.en}`, `the review (${lang})`);
  await look(guest, 'review', lang, checkout.getByText(`${kilos(12, lang)} ${TITLE.en}`).first());
  if (lang === 'en') await send.tap();
}
await checkout.locator('[data-keep-order]').waitFor();
const code = (await checkout.innerText()).match(/[A-Z]{2}-[A-Z0-9]{6}/)[0];
console.log('3 the cart takes what is typed, says how many there are and may be, and the order goes through');

// 4. What both sides read.
const parts = await done(asShop('GET', `/api/v1${seller}/orders?limit=50`), 'the orders of the shop');
const mine = parts.find((one) => one.order_code === code);
const track = await checkout.locator('a[href*="/track/"]').first().getAttribute('href');
for (const lang of LANGS) {
  await shop.goto(`${BASE}/${lang}${seller}/orders/${mine.id}`, { waitUntil: 'networkidle' });
  await reads(main(shop), `${kilos(12, lang)} ${TITLE.en}`, `the shop's order (${lang})`);
  await look(shop, 'order-shop', lang);
  await guest.goto(`${BASE}${track.replace(/^(https?:\/\/[^/]+)?\/(en|am)\//, `/${lang}/`)}`, { waitUntil: 'networkidle' });
  await reads(main(guest), `${kilos(12, lang)} ${TITLE.en}`, `the buyer's order (${lang})`);
  await look(guest, 'order-buyer', lang);
}
for (const step of ['confirm', 'ready', 'dispatch']) await done(asShop('POST', `/api/v1${seller}/orders/${mine.id}/${step}`, {}), step);
await guest.reload({ waitUntil: 'networkidle' });
const handover = (await main(guest).innerText()).match(/\b\d{6}\b/)[0];
await done(asShop('POST', `/api/v1${seller}/orders/${mine.id}/handover`, { code: handover }), 'the handover');
const report = guest.locator('[data-report-problem]');
for (const lang of ['am', 'en']) {
  await guest.goto(guest.url().replace(/\/(en|am)\/track\//, `/${lang}/track/`), { waitUntil: 'networkidle' });
  await main(guest).getByRole('button', { name: WORDS[lang].orders.problem }).first().tap();
  await report.locator('select').first().selectOption({ label: kilos(3, lang) });
  await report.locator('textarea').fill(lang === 'am' ? 'ሦስት ኪሎው እርጥብ ነው።' : 'Three kilos are damp.');
  await look(guest, 'problem', lang, report);
}
await report.getByRole('button', { name: t.orders.problemSend }).tap();
await main(guest).getByText(`${kilos(3, 'en')} ${TITLE.en}`).first().waitFor();
await shop.goto(`${BASE}/en${seller}/orders/${mine.id}`, { waitUntil: 'networkidle' });
await reads(main(shop), `${kilos(3, 'en')} ${TITLE.en}`, "the shop's page of the problem");
console.log('4 the buyer, the shop and a problem read kilos');

// 5. One is open, with a number that nobody has confirmed.
const other = await open('other');
await other.goto(`${BASE}/en`);
const asks = caller(other);
const who = { recipient_name: `Demo Guest ${RUN}`, phone: `0955${RUN}`, delivery_area_id: area.id, landmark: 'The demo gate' };
const deliveries = [{ store_slug: 'merkato-mobile', method: 'seller_rider' }];
await done(asks('PUT', `/api/v1/cart/items/${listed.offer_id}`, { quantity: 1 }), 'the cart');
const quote = await done(asks('POST', '/api/v1/checkout/guest/quote', { guest: who, deliveries }), 'the quote');
await done(asks('POST', '/api/v1/checkout/guest', { guest: who, deliveries, payment_method: 'cash', expected_total_santim: quote.grand_total_santim, idempotency_key: `what-the-shop-has-${RUN}` }), 'the order');
await done(asks('PUT', `/api/v1/cart/items/${listed.offer_id}`, { quantity: 6 }), 'the cart');
const links = new Set();
const its = async () => links.add(await other.locator('[data-room] [data-confirm-number]').getByRole('link').getAttribute('href'));
for (const lang of LANGS) {
  await other.goto(`${BASE}/${lang}${place}`, { waitUntil: 'networkidle' });
  await other.locator('[data-room] [data-confirm-number]').getByRole('link').waitFor();
  await its();
  await look(other, 'product-open-order', lang, other.locator('[data-room]'));
  await other.goto(`${BASE}/${lang}/cart`, { waitUntil: 'networkidle' });
  await other.locator('[data-room] [data-confirm-number]').getByRole('link').waitFor();
  await its();
  await look(other, 'cart-limit', lang, other.locator('[data-room]'));
  await other.goto(`${BASE}/${lang}/checkout/guest`, { waitUntil: 'networkidle' });
  await other.locator('[data-room]').getByRole('link').waitFor();
  await look(other, 'checkout-limit', lang, other.locator('[data-room]'));
  // It leads to the button itself, which comes a moment after the page.
  await other.locator('[data-room]').getByRole('link').tap();
  await other.locator('#confirm [data-confirm-number]').getByRole('link').waitFor();
  await other.waitForFunction(() => { const at = document.querySelector('#confirm')?.getBoundingClientRect(); return at && at.top >= 0 && at.top < window.innerHeight / 2; });
  // One more of what lies there six times: nothing is taken away, and it says so.
  await other.goto(`${BASE}/${lang}${place}`, { waitUntil: 'networkidle' });
  await main(other).getByRole('button', { name: WORDS[lang].product.addToCart }).first().tap();
  await main(other).getByText(fill(WORDS[lang].product.inCart, { count: 6 })).first().waitFor();
}
expect(links.size === 1, `looking at pages made ${links.size} links to the bot`);
// What these pages weigh now.
const states = [[await shop.context().storageState(), [`/en${seller}/listings/new`, `/en${seller}/listings/${productId}`, `/en${seller}/offers`]], [await other.context().storageState(), [`/en${place}`, '/en/cart', '/en/checkout/guest']]];
for (const [state, paths] of states) {
  for (const path of paths) {
    const found = await weigh(browser, state, path);
    console.log(`  ${weightOf(found)}`);
    expect(found.all <= 210 && found.script <= 170, `too heavy: ${weightOf(found)}`);
  }
}
console.log('5 an open order is said before the next one is begun');
nothingElseWentWrong([]);
await browser.close();
