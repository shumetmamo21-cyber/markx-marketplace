// A stock that is right (D-185), on a 360-pixel phone with a touch screen, in a real browser against a running
// API (8000) and web app (3000) filled by scripts/seed_demo.py (DEMO data):
//
//   node e2e/right-stock.mjs [screenshot-folder]
//
// 1. A shop has three pieces. One is delivered, one is sold over the counter: it counts one, types one, and
//    buyers can order it.
// 2. One is on its way and two are kept for orders: the page says so. A smaller number names these orders,
//    and each leads to its own page.
// 3. Another piece was sent for one that was wrong: the first one goes back on sale with one press.
//
// Everything in English and in Amharic, with the accessibility check.
import { randomInt } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

import { accessible, BASE, caller, expect, fits, main, nothingElseWentWrong, PHONE, SHOPS, signIn, watch, weigh, weightOf } from './phone.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const LANGS = ['am', 'en'];
const WORDS = Object.fromEntries(LANGS.map((lang) => [lang, JSON.parse(readFileSync(new URL(`../messages/${lang}.json`, import.meta.url), 'utf8'))]));
const { en } = WORDS;
const RUN = `${randomInt(1e5, 1e6)}`;
const SHOP = 'bole-phone-house';
const plain = async (part) => (await part.innerText()).replace(/\s+/g, ' ');
/** The words of a text before the first thing that is filled in, or between two. */
const pieces = (words) => words.split(/\{\w+\}/).map((one) => one.trim()).filter((one) => one.length > 3);

const shot = async (page, name, lang) => {
  if (!shots) return;
  await page.addStyleTag({ content: '.bottom-bar, .buy-bar { position: static !important; }' });
  for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
    await page.setViewportSize(size);
    await page.waitForTimeout(200);
    await page.screenshot({ path: `${shots}/right-stock-${name}-${device}-${lang}.png`, fullPage: true });
  }
};
const inBoth = async (page, path, name, says, not = () => []) => {
  for (const lang of LANGS) {
    await page.goto(`${BASE}/${lang}${path}`, { waitUntil: 'networkidle' });
    const words = await plain(main(page));
    for (const part of says(WORDS[lang])) expect(words.includes(part.replace(/\s+/g, ' ')), `${name} (${lang}) does not say "${part}": ${words.slice(0, 3000)}`);
    for (const part of not(WORDS[lang])) expect(!words.includes(part.replace(/\s+/g, ' ')), `${name} (${lang}) still says "${part}"`);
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
const browser = await chromium.launch();
try {
  const open = async (who, phone, next = '/en') => {
    const page = await (await browser.newContext(PHONE)).newPage();
    watch(page, who);
    await page.goto(phone ? `${BASE}/en/sign-in?next=${next}` : `${BASE}/en`);
    if (phone) {
      await signIn(page, phone);
      await page.waitForURL((url) => !url.pathname.endsWith('/sign-in'));
    }
    return page;
  };
  const shop = await open('the shop', SHOPS[SHOP], '/en/seller');
  const asShop = caller(shop);
  const id = (await done(asShop('GET', '/api/v1/me'), 'the shop')).sellers.find((one) => one.store_slug === SHOP).seller_id;
  const offers = (await done(asShop('GET', `/api/v1/seller/${id}/offers?lang=en`), 'the offers')).filter((one) => one.status === 'active' && one.delivers_by_seller_rider && one.price_santim < 4_000_000);
  expect(offers.length > 0, 'the demo shop has nothing to send');
  const [offer] = offers;
  const names = [];
  for (const lang of LANGS) names.push({ lang, label: (await done(asShop('GET', `/api/v1/seller/${id}/offers?lang=${lang}`), 'the offers')).find((one) => one.id === offer.id).variant_label });
  await done(asShop('PUT', `/api/v1/seller/${id}/hours`, { week: Array(7).fill({ open: '00:00', close: '24:00' }) }), 'the hours');
  // What earlier journeys have left of it stays kept; three more are free.
  const now = async () => (await done(asShop('GET', `/api/v1/seller/${id}/offers?lang=en`), 'the offers')).find((one) => one.id === offer.id);
  const old = (await now()).reserved;
  await done(asShop('PUT', `/api/v1/seller/${id}/offers/${offer.id}/stock`, { on_hand: old + 3 }), 'the stock');
  const area = (await done(asShop('GET', '/api/v1/delivery/zones'), 'the areas')).flatMap((zone) => zone.areas ?? [])[0];
  let people = 0;
  const orders = async () => {
    people += 1;
    const page = await open(`buyer ${people}`, `09${30 + people}${RUN}`);
    const call = caller(page);
    const address = await done(call('POST', '/api/v1/me/addresses', { recipient_name: 'Selam Demo', phone: `0911${RUN}`, delivery_area_id: area.id, landmark: 'Demo building, second floor' }), 'the address');
    await done(call('PUT', `/api/v1/cart/items/${offer.id}`, { quantity: 1 }), 'the cart');
    const deliveries = [{ store_slug: SHOP, method: 'seller_rider' }];
    const quote = await done(call('POST', '/api/v1/checkout/quote?lang=en', { address_id: address.id, deliveries }), 'the quote');
    const order = await done(call('POST', '/api/v1/checkout?lang=en', { address_id: address.id, deliveries, payment_method: 'cash', expected_total_santim: quote.grand_total_santim, idempotency_key: `right-stock-${RUN}-${people}` }), 'the order');
    return { page, call, order, part: order.seller_orders[0].id };
  };
  const steps = async ({ part }, ...names) => {
    for (const name of names) await done(asShop('POST', `/api/v1/seller/${id}/orders/${part}/${name}`, {}), name);
  };
  const delivered = async (one) => {
    await steps(one, 'confirm', 'ready', 'dispatch');
    const code = (await done(one.call('GET', `/api/v1/me/orders/${one.order.id}`), 'the order')).seller_orders[0].handover_code;
    await done(asShop('POST', `/api/v1/seller/${id}/orders/${one.part}/handover`, { code }), 'the code');
  };
  const list = `/seller/${id}/offers`;
  /** The row of this one: its name in the language of the page, and its version. */
  const row = () => main(shop).locator('li', { has: shop.locator('[data-stock]') }).filter({ has: shop.locator(`a[href*="${offer.product_id}"]`) }).filter({ hasText: names.find((one) => shop.url().includes(`/${one.lang}/`)).label }).first();
  const says = (t, inShop, kept, free) => t.seller.stockNumbers.replace('{shop}', inShop).replace('{kept}', kept).replace('{free}', free);
  const types = async (number) => {
    await row().locator('input[name=stock]').fill(String(number));
    await row().getByRole('button', { name: en.seller.save, exact: true }).first().tap();
  };

  // 1. The founder's example.
  const first = await orders();
  await delivered(first);
  await inBoth(shop, list, 'counted-before', (t) => [t.seller.stockHint, says(t, old + 2, old, 2)]);
  await types(old + 1);
  await row().getByText(says(en, old + 1, old, 1)).waitFor();
  const page = await done(caller(first.page)('GET', `/api/v1/catalog/products/${offer.product_slug}/offers`), 'the product');
  expect(page.offers.find((one) => one.id === offer.id)?.available === 1, `buyers cannot order what lies on the shelf: ${JSON.stringify(page.offers.filter((one) => one.store_slug === SHOP))}`);
  console.log('1 one was delivered and one sold over the counter: the shop types one, and buyers can order it');

  // 2. Below what is kept.
  await types(old + 3);
  await row().getByText(says(en, old + 3, old, 3)).waitFor();
  const [road, second, third] = [await orders(), await orders(), await orders()];
  await steps(road, 'confirm', 'ready', 'dispatch');
  await inBoth(shop, list, 'on-the-way', (t) => [says(t, old + 2, old + 2, 0), pieces(t.seller.stockAway)[0]]);
  for (const lang of LANGS) {
    await shop.goto(`${BASE}/${lang}${list}`, { waitUntil: 'networkidle' });
    await row().locator('input[name=stock]').fill(String(old + 1));
    await row().getByRole('button', { name: WORDS[lang].seller.save, exact: true }).first().tap();
    const named = row().locator('[data-kept-orders]');
    await named.waitFor();
    for (const one of [second, third]) expect(await named.locator(`a[href="/${lang}/seller/${id}/orders/${one.part}"]`).count() === 1, `an order that is kept is not named (${lang})`);
    expect(!(await plain(named)).includes(road.order.code), 'an order whose goods are on their way is named');
    await accessible(shop, `a number below what is kept (${lang})`);
    await fits(shop, `a number below what is kept (${lang})`);
    await shot(shop, 'below-kept', lang);
  }
  await row().locator(`[data-kept-orders] a[href$="/orders/${second.part}"]`).tap();
  await shop.waitForURL(`${BASE}/en/seller/${id}/orders/${second.part}`);
  console.log('2 two are kept, one is on its way; a smaller number names the two orders and leads to them');

  // 3. Another piece.
  await done(asShop('PUT', `/api/v1/seller/${id}/offers/${offer.id}/stock`, { on_hand: old + 4 }), 'the stock');
  const wrong = `/api/v1/me/orders/${first.order.id}/seller-orders/${first.part}/problem`;
  await done(first.call('POST', wrong, { problem_type: 'damaged', description: 'The screen is cracked (DEMO).', wish: 'another_piece' }), 'the problem');
  await done(asShop('POST', `/api/v1/seller/${id}/orders/${first.part}/problem/answer`, { way: 'another_piece' }), 'the offer');
  const number = (await done(first.call('GET', `/api/v1/me/orders/${first.order.id}`), 'the order')).seller_orders[0].problem.offer.number;
  await done(first.call('POST', `${wrong}/answer`, { yes: true, offer_number: number }), 'the yes');
  await done(asShop('POST', `/api/v1/seller/${id}/orders/${first.part}/problem/done`, {}), 'the other piece');
  await done(first.call('POST', `${wrong}/done`, { yes: true }), 'it is there');
  const before = await now();
  await inBoth(shop, `/seller/${id}/orders/${first.part}`, 'first-piece', (t) => [t.settle.firstTitle, t.settle.firstLead, t.settle.goodsGood]);
  await main(shop).locator('[data-goods-back] input[type=checkbox]').first().tap();
  await main(shop).getByRole('button', { name: en.settle.goodsGood, exact: true }).tap();
  await main(shop).locator('[data-goods-back]').waitFor({ state: 'detached' });
  const after = await now();
  expect(after.on_hand === before.on_hand + 1 && after.available === before.available + 1, `the first piece is not on sale again: ${JSON.stringify([before, after])}`);
  console.log('3 another piece was sent, and the first one is on sale again with one press');

  await inBoth(shop, '/selling', 'guide', (t) => [t.guide.price3]);
  const heavy = await weigh(browser, await shop.context().storageState(), `/am${list}`);
  expect(heavy.all <= 210 && heavy.script <= 170, `over the page-weight budget: ${weightOf(heavy)}`);
  console.log(`  ${weightOf(heavy)}`);
  for (const one of [second, third]) await done(one.call('POST', `/api/v1/me/orders/${one.order.id}/seller-orders/${one.part}/cancel`, {}), 'the end');
  for (const step of ['delivery-failed', 'return']) await done(asShop('POST', `/api/v1/seller/${id}/orders/${road.part}/${step}`, { reason: 'Nobody was there (DEMO)' }), step);
  nothingElseWentWrong([['the shop', 409], ['the shop', 409]]);
  console.log('all steps passed');
} finally {
  await browser.close();
}
