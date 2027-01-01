// What the last check found when it played a real week with all parts together (D-207), on a 360-pixel phone in
// a real browser against a running API (8000) and web app (3000) filled by scripts/seed_demo.py (DEMO
// data). It shares Telegram's surroundings with `inside-telegram.mjs`, which has the shop owner who has only
// Telegram:
//
//   MARKX_TELEGRAM_BOT_TOKEN=... MARKX_TELEGRAM_BOT_USERNAME=... MARKX_TELEGRAM_WEBHOOK_SECRET=... \
//     node e2e/a-week-played.mjs [screenshot-folder]
//
// 1. Before staff have entered a neighbourhood, a buyer in Addis Ababa types the own one, and it is there.
// 2. The list for Telegram names nothing digital, and the page says so.
// 3. A shop reads the fee of a dear order as what it is: the most for one order, and no share.
// 4. In the app "Show more" on the home page comes to its end, also where something digital is for sale.
// 5. Help says where somebody deletes the own account, and the way is there.
import { randomInt } from 'node:crypto';
import { createRequire } from 'node:module';

import { messages } from './name.mjs';
import { accessible, BASE, birr, caller, expect, fits, main, nothingElseWentWrong, PHONE, SHOPS, signIn, watch } from './phone.mjs';
import { prepared, python } from './telegram-app.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const WORDS = { en: messages('en'), am: messages('am') };
const { en } = WORDS;
const SHOP = 'piassa-electronics';
const RUN = randomInt(1e5, 1e6);
const DEAR = 5_000_000; // as much as somebody new may order at once; of it the fee is the most already
const shot = async (page, name, lang) => {
  if (!shots) return;
  await page.screenshot({ path: `${shots}/a-week-played-${name}-phone-${lang}.png`, fullPage: true });
  await page.setViewportSize({ width: 1024, height: 768 });
  await page.waitForTimeout(200);
  await page.screenshot({ path: `${shots}/a-week-played-${name}-desktop-${lang}.png`, fullPage: true });
  await page.setViewportSize(PHONE.viewport);
};
/** One page in both languages: what it says and does not say, looked at, and its picture. */
const looked = async (page, path, name, says, never = () => []) => {
  for (const lang of ['am', 'en']) {
    await page.goto(`${BASE}/${lang}${path}`, { waitUntil: 'networkidle' });
    const text = (await main(page).innerText()).replaceAll('\u00a0', ' ');
    for (const words of says(WORDS[lang])) expect(text.includes(words.replaceAll('\u00a0', ' ')), `${name} (${lang}) does not say: ${words}`);
    for (const words of never(WORDS[lang])) expect(!text.includes(words), `${name} (${lang}) says: ${words}`);
    await accessible(page, `${name} (${lang})`);
    await fits(page, `${name} (${lang})`);
    await shot(page, name, lang);
  }
};
const done = async (answer, what) => {
  const { status, body } = await answer;
  expect(status >= 200 && status < 300, `${what}: ${status} ${JSON.stringify(body)}`);
  return body;
};
/** Neighbourhoods of Addis Ababa, off and on again: those that were on. */
const neighbourhoods = (on) => python(`
import sys
from sqlalchemy import text
from markx.core.db import session_scope
with session_scope() as db:
    db.execute(text("update delivery_areas set is_active = :on where zone_id in (select z.id from delivery_zones z join towns t on t.id = z.town_id where t.code = 'addis_ababa')"), {"on": sys.argv[1] == "on"})
`, on ? 'on' : 'off');

const browser = await chromium.launch();
const phone = async (who) => {
  const page = await (await browser.newContext(PHONE)).newPage();
  page.setDefaultTimeout(15_000);
  watch(page, who);
  return page;
};

try {
  prepared(true);
  const shop = await phone('shop');
  await shop.goto(`${BASE}/en/sign-in?next=/en/seller`);
  await signIn(shop, SHOPS[SHOP]);
  await shop.waitForURL((url) => !url.pathname.endsWith('/sign-in'));
  const asShop = caller(shop);
  const seller = (await asShop('GET', '/api/v1/me')).body.sellers.find((one) => one.store_slug === SHOP).seller_id;
  await done(asShop('PUT', `/api/v1/seller/${seller}/buyer-payment-account`, { kind: 'telebirr', account_name: 'Piassa Electronics (DEMO)', account_number: '0911 000 998' }), 'where buyers pay');
  const puts = (more) => shop.evaluate(async ([id, listing]) => {
    const csrf = decodeURIComponent((document.cookie.split('; ').find((c) => c.startsWith('markx_csrf=')) || '=').split('=')[1]);
    const categories = await (await fetch('/api/v1/catalog/categories?lang=en')).json();
    const all = (list) => list.flatMap((one) => [one, ...all(one.children ?? [])]);
    const canvas = Object.assign(document.createElement('canvas'), { width: 400, height: 300 });
    canvas.getContext('2d').fillRect(40, 40, 200, 120);
    const photo = await new Promise((resolve) => canvas.toBlob(resolve, 'image/png'));
    const form = new FormData();
    form.append('listing', JSON.stringify({ category_id: all(categories).at(-1).id, description_en: 'Made up for the demo.', condition: 'new', handmade: false, accepts_banned_list: true, ...listing }));
    form.append('photos', photo, 'photo.png');
    const answer = await fetch(`/api/v1/seller/${id}/listings?lang=en`, { method: 'POST', body: form, headers: { 'X-MarkX-Client': 'web', 'X-CSRF-Token': csrf } });
    return { status: answer.status, body: await answer.json() };
  }, [seller, more]);
  const key = await done(puts({ title_en: `Course key ${RUN} (DEMO)`, price_santim: 15_000, quantity: 0, digital_delivery: 'key', delivers_by_seller_rider: false, offers_shop_collection: false }), 'something digital');
  const dear = await done(puts({ title_en: `Big generator ${RUN} (DEMO)`, price_santim: DEAR, quantity: 2, delivers_by_seller_rider: true, offers_shop_collection: true }), 'something dear');
  // Their pictures are made by the worker, and only then they are for sale.
  for (let n = 0; n < 2; n += 1) python('from markx.worker import runner; runner.main(["--once"])');

  // 1. Where to?
  neighbourhoods(false);
  const buyer = await phone('buyer');
  for (const lang of ['am', 'en']) {
    const t = WORDS[lang].town;
    await buyer.goto(`${BASE}/${lang}/deliver-to?next=/${lang}/search`, { waitUntil: 'networkidle' });
    await buyer.locator('[data-place-finder] input[type=search]').fill('Kality');
    await main(buyer).getByRole('button', { name: t.notThere }).tap();
    const region = main(buyer).locator('select');
    await region.waitFor();
    const addis = (await region.locator('option').allTextContents()).find((name) => /Addis Ababa|አዲስ አበባ/.test(name));
    expect(addis, `Addis Ababa is not among the regions (${lang})`);
    await region.selectOption({ label: addis });
    expect(!(await main(buyer).getByText(t.nearest).count()), 'somebody is sent to a list that is empty');
    await accessible(buyer, `another place in Addis Ababa (${lang})`);
    await shot(buyer, 'place', lang);
    await main(buyer).getByRole('button', { name: t.use, exact: true }).tap();
    await buyer.waitForURL((url) => url.pathname === `/${lang}/search`);
    expect((await buyer.locator('[data-deliver-to]').first().innerText()).includes('Kality'), 'the place is not remembered');
  }
  neighbourhoods(true);
  console.log('1 a buyer in Addis Ababa types the own neighbourhood while none is entered');

  // 2. The list for Telegram.
  await looked(shop, `/seller/${seller}/price-list`, 'price-list', (t) => [t.telegramApp.copyNoDigital]);
  const list = await done(asShop('GET', `/api/v1/seller/${seller}/price-list?list_lang=en&lang=en`), 'the list');
  expect(list.text.includes(`Course key ${RUN}`) && !list.text_for_telegram.includes(`Course key ${RUN}`), 'something digital stands in the list for Telegram, or not in the other');
  console.log('2 nothing digital in the list for Telegram, and the page says so');

  // 3. A dear order, which its buyer picks up.
  const asBuyer = caller(buyer);
  await done(asBuyer('POST', '/api/v1/auth/email/register', { name: 'Hirut Tadesse (DEMO)', email: `hirut${RUN}@example.com`, password: 'journey-only-password-1', language: 'en' }), 'registering');
  await done(asBuyer('PUT', `/api/v1/cart/items/${dear.offer_id}`, { quantity: 1 }), 'the cart');
  const deliveries = [{ store_slug: SHOP, method: 'shop_collection' }];
  const who = { recipient_name: 'Hirut Tadesse (DEMO)', phone: `09${randomInt(1e7, 1e8)}` };
  const quote = await done(asBuyer('POST', '/api/v1/checkout/quote', { deliveries, pick_up: who }), 'the quote');
  const order = await done(asBuyer('POST', '/api/v1/checkout', { deliveries, pick_up: who, payment_method: 'telebirr', expected_total_santim: quote.grand_total_santim, idempotency_key: `a-week-played-${RUN}` }), 'the order');
  const part = order.seller_orders[0].id;
  const fee = await done(asShop('GET', `/api/v1/seller/${seller}/orders/${part}`), 'the order of the shop');
  expect(fee.fee_cap_santim && fee.fee_cap_santim <= DEAR * 0.03, 'there is no most, or it is not reached');
  const most = (t) => (fee.fee_free_until ? t.seller.feeFoundingMostBeforeAccept : t.seller.feeMostBeforeAccept).split(/[{}]/).at(fee.fee_free_until ? -1 : 2).split(/[.።]/)[0];
  await looked(shop, `/seller/${seller}/orders/${part}`, 'fee', (t) => [most(t), ...(t === en ? [birr(fee.fee_cap_santim)] : [])], () => ['3%']);
  await done(asBuyer('POST', `/api/v1/me/orders/${order.id}/seller-orders/${part}/cancel`, { reason: null }), 'cancelling it');
  console.log('3 the fee of a dear order is called the most for one order');

  // 4. The home page of the app.
  const app = await phone('app');
  await app.goto(`${BASE}/en?app=1`);
  await app.waitForURL(`${BASE}/en`);
  await app.waitForLoadState('networkidle');
  const more = main(app).getByRole('link', { name: en.home.showMore });
  for (let presses = 0; await more.count(); presses += 1) {
    expect(presses < 20, '"Show more" never ends');
    const before = await main(app).locator('a[href*="/p/"]').count();
    await more.first().tap();
    await app.waitForFunction((n) => document.querySelectorAll('main a[href*="/p/"]').length > n, before).catch(() => { throw new Error('"Show more" brought nothing more'); });
    await app.waitForLoadState('networkidle');
  }
  expect(!(await main(app).innerText()).includes(`Course key ${RUN}`), 'something digital is shown in the app');
  console.log('4 "Show more" comes to its end in the app');

  // 5. Help.
  await looked(buyer, '/help', 'help', (t) => [t.help.dataText]);
  await buyer.goto(`${BASE}/en/account?show=help`, { waitUntil: 'networkidle' });
  console.log('5 help says where the own account is deleted');

  for (const one of [key, dear]) await asShop('POST', `/api/v1/seller/${seller}/listings/${one.product_id}/end`, {});
  nothingElseWentWrong([]);
  console.log('a week, played: ok');
} finally {
  neighbourhoods(true);
  prepared(false);
  await browser.close();
}
