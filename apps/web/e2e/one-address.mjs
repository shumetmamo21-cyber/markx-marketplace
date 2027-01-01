// Many buyers behind one network address (D-208), on a 360-pixel phone in a real browser against a running
// API (8000) and web app (3000) filled by scripts/seed_demo.py (DEMO data). The API needs the test-only
// values of `telegram-connection`, and so does this one: it plays Telegram. Nothing leaves this machine:
//
//   MARKX_TELEGRAM_WEBHOOK_SECRET=… MARKX_DEMO_TOTP_SECRET=… node e2e/one-address.mjs [screenshot-folder]
//
// The limit of a whole address is set so low that somebody meets it (no honest buyer does as MarkX ships).
// 1. A stranger behind this address has an order. The next guest is not sent away: the page says that it
//    has nothing to do with them, how they go on with one press, and from when without Telegram.
// 2. Another number in Telegram than in the order: the page says so. The right one: the order goes through
//    with everything that was typed.
// 3. The shop reads that nobody confirmed the stranger's number, and nothing of that kind about the other.
// 4. "Today" says how many were turned away, and by which rule.
import { spawnSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { createRequire } from 'node:module';

import { messages } from './name.mjs';
import { accessible, BASE, caller, expect, findOffers, fits, letters, main, nothingElseWentWrong, PHONE, SHOPS, signIn, signInStaff, watch } from './phone.mjs';
import { choosePlace } from './place.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const API = process.env.MARKX_API_ORIGIN || 'http://127.0.0.1:8000';
const SECRET = process.env.MARKX_TELEGRAM_WEBHOOK_SECRET;
expect(SECRET, 'set MARKX_TELEGRAM_WEBHOOK_SECRET to the test-only value the API was started with');
const shots = process.argv[2];
const WORDS = { en: messages('en'), am: messages('am') };
const RUN = `${randomInt(1e5, 1e6)}`;
const TELEGRAM = 830_000_000 + randomInt(1e7);
let updateId = randomInt(1_000_000_000);
const from = { id: TELEGRAM, is_bot: false, first_name: 'Journey', language_code: 'en' };
async function bot(message) {
  const answer = await fetch(`${API}/api/v1/telegram/webhook`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Telegram-Bot-Api-Secret-Token': SECRET }, body: JSON.stringify({ update_id: ++updateId, message: { message_id: 1, date: Math.floor(Date.now() / 1000), from, chat: { id: TELEGRAM, type: 'private' }, ...message } }) });
  expect(answer.status === 200, `the webhook answered ${answer.status}`);
  return answer.json();
}
function setLimit(value) {
  const done = spawnSync('uv', ['run', 'python', '-c', `import sys
from markx.core import settings_store
from markx.core.db import session_scope
with session_scope() as db:
    settings_store.set_setting(db, "guest_checkout.max_open_orders_per_ip", int(sys.argv[1]))`, String(value)], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(done.status === 0, done.stderr.slice(-400));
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
const both = async (page, name, lang, part) => {
  await accessible(page, `${name} (${lang})`);
  await fits(page, `${name} (${lang})`);
  await letters(page, 2);
  await fits(page, `${name} (${lang}), letters twice as large`);
  await letters(page, 1);
  if (!shots) return;
  for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
    await page.setViewportSize(size);
    await part?.scrollIntoViewIfNeeded();
    await page.waitForTimeout(300);
    await page.screenshot({ path: `${shots}/one-address-${name}-${device}-${lang}.png` });
  }
};

try {
  // 1. Somebody else behind this address has an order.
  const stranger = await open('stranger');
  await stranger.goto(`${BASE}/en`);
  const asStranger = caller(stranger);
  const { store, offers } = await findOffers(asStranger, (own) => own.filter((one) => one.price_santim < 4_000_000).slice(0, 1));
  const area = (await done(asStranger('GET', '/api/v1/delivery/zones'), 'the areas')).find((zone) => zone.areas.length).areas[0];
  const guestOf = (phone) => ({ recipient_name: `Demo Guest ${RUN}`, phone, delivery_area_id: area.id, landmark: 'The demo gate' });
  const deliveries = [{ store_slug: store, method: 'seller_rider' }];
  const orders = async (asks, phone, key) => {
    await done(asks('PUT', `/api/v1/cart/items/${offers[0].id}`, { quantity: 1 }), 'the cart');
    const quote = await done(asks('POST', '/api/v1/checkout/guest/quote', { guest: guestOf(phone), deliveries }), 'the quote');
    return asks('POST', '/api/v1/checkout/guest', { guest: guestOf(phone), deliveries, payment_method: 'cash', expected_total_santim: quote.grand_total_santim, idempotency_key: key });
  };
  const first = await done(orders(asStranger, `0911${RUN}`, `one-address-${RUN}-1`), "the stranger's order");
  setLimit(1);
  const phone = `0922${RUN}`;
  let code = null;
  for (const lang of ['am', 'en']) {
    const t = WORDS[lang];
    const guest = await open('guest');
    await guest.goto(`${BASE}/${lang}`);
    await done(caller(guest)('PUT', `/api/v1/cart/items/${offers[0].id}`, { quantity: 1 }), 'the cart');
    await done(caller(guest)('GET', '/api/v1/cart'), 'the cart');
    await guest.goto(`${BASE}/${lang}/checkout/guest`, { waitUntil: 'networkidle' });
    const place = main(guest);
    await place.locator('input[name=recipient]').fill(`Demo Guest ${RUN}`);
    await place.locator('input[name=phone]').fill(phone);
    await choosePlace(place, lang === 'am' ? area.name_am : area.name_en);
    await place.locator('input[name=landmark]').fill('The demo gate');
    await place.getByRole('button', { name: t.checkout.review, exact: true }).tap();
    const send = place.getByRole('button', { name: new RegExp(`^${t.checkout.place}`) });
    await send.tap();
    const way = place.locator('[data-confirm-number]');
    await way.waitFor();
    const link = way.getByRole('link');
    await link.waitFor();
    const text = await place.locator('[data-checkout-problem]').innerText();
    expect(!text.includes(first.order_code), "the page names a stranger's order");
    await both(guest, 'limit', lang, way);

    // 2. Telegram, played: another number first, then the one of the order.
    const payload = async () => new URL(await link.getAttribute('href')).searchParams.get('start');
    const beside = guest.context().waitForEvent('page');
    const start = await payload();
    await guest.evaluate(() => document.querySelector('[data-confirm-number] a').removeAttribute('href'));
    await way.locator('a').evaluate((a) => a.click());
    void beside.catch(() => undefined);
    const asked = await bot({ text: `/start ${start}` });
    expect(asked.reply_markup?.keyboard?.[0]?.[0]?.request_contact, 'the bot does not ask for the number');
    await bot({ contact: { phone_number: `+251933${RUN}`, first_name: 'Journey', user_id: TELEGRAM } });
    await place.locator('[data-confirm-number=another]').waitFor();
    await both(guest, 'another', lang, way);
    await link.waitFor();
    const again = await payload();
    await guest.evaluate(() => document.querySelector('[data-confirm-number] a').removeAttribute('href'));
    await way.locator('a').evaluate((a) => a.click());
    await bot({ text: `/start ${again}` });
    await bot({ contact: { phone_number: `+251922${RUN}`, first_name: 'Journey', user_id: TELEGRAM } });
    await place.locator('[data-confirm-number=confirmed]').waitFor();
    await both(guest, 'confirmed', lang, way);
    if (lang === 'am') continue; // one order with this number at a time
    expect(await place.locator('input[name=landmark]').inputValue() === 'The demo gate', 'what was typed is gone');
    await send.tap();
    await place.locator('[data-keep-order]').waitFor();
    code = (await place.innerText()).match(/[A-Z]{2}-[A-Z0-9]{6}/)[0];
  }
  console.log('1, 2 the limit of an address: nobody is sent away, and the own number takes the order through');

  // 3. The shop.
  const shop = await open('shop');
  await shop.goto(`${BASE}/en/sign-in?next=/en/seller`);
  await signIn(shop, SHOPS[store]);
  await shop.waitForURL((url) => !url.pathname.endsWith('/sign-in'));
  const asShop = caller(shop);
  const seller = (await asShop('GET', '/api/v1/me')).body.sellers.find((one) => one.store_slug === store).seller_id;
  const parts = await done(asShop('GET', `/api/v1/seller/${seller}/orders?limit=50`), 'the orders of the shop');
  const [unknown, known] = [first.order_code, code].map((one) => parts.find((part) => part.order_code === one));
  for (const [step, words] of [[null, 'callFirstLater'], ['confirm', 'callFirst']]) {
    if (step) await done(asShop('POST', `/api/v1/seller/${seller}/orders/${unknown.id}/${step}`, {}), step);
    for (const lang of ['am', 'en']) {
      await shop.goto(`${BASE}/${lang}/seller/${seller}/orders/${unknown.id}`, { waitUntil: 'networkidle' });
      const note = main(shop).locator('[data-call-first]');
      await note.getByText(WORDS[lang].seller[words]).waitFor();
      await both(shop, step ? 'shop-accepted' : 'shop-new', lang, note);
    }
  }
  await shop.goto(`${BASE}/en/seller/${seller}/orders/${known.id}`, { waitUntil: 'networkidle' });
  expect(await main(shop).locator('[data-call-first]').count() === 0, 'a confirmed number is called unconfirmed');
  console.log('3 the shop reads whom to call before it packs');

  // 4. The founder.
  const staff = await open('staff');
  const refusals = await signInStaff(staff, process.env.MARKX_DEMO_TOTP_SECRET);
  for (const lang of ['am', 'en']) {
    await staff.goto(`${BASE}/${lang}/admin`, { waitUntil: 'networkidle' });
    const part = main(staff).locator('[data-refused]');
    expect(Number(await part.getAttribute('data-refused')) >= 2, 'whoever was turned away is not counted');
    await part.getByText(WORDS[lang].today.refused_others).waitFor();
    await both(staff, 'today', lang, part);
  }
  console.log('4 "Today" says how many were turned away, and by which rule');
  nothingElseWentWrong([...Array(8).fill(['guest', 409]), ...Array(refusals).fill(['staff', 401])]);
  console.log('one address ok');
} finally {
  setLimit(200);
  await browser.close();
}
