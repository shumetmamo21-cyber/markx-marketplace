// What the last check with all parts together found (D-212), in a real browser on a phone of 360 pixels, against a
// running production build and API with the demo data:
//
//   node e2e/last-check.mjs [screenshot-folder]
//
// 1. What costs more than somebody new may order for says so on its page, in the cart, before the address, and to
//    its shop; and not only at "Place order".
// 2. The form for one product leads to the posts of the shop's own channel.
// 3. The lists of orders, the shop's and the buyer's, say which size it is.
// 4. "Today" says how many problems shops and buyers settle themselves.
import { spawnSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { createRequire } from 'node:module';

import { messages } from './name.mjs';
import { accessible, BASE, caller, expect, fits, letters, nothingElseWentWrong, PHONE, SHOPS, signIn, signInStaff, watch } from './phone.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const RUN = `${randomInt(1e5, 1e6)}`;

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
/** One page or a part of it, looked at in both sizes of a screen. */
const look = async (page, name, lang, part) => {
  await accessible(page, `${name} (${lang})`);
  await fits(page, `${name} (${lang})`);
  await letters(page, 2);
  await fits(page, `${name} (${lang}), letters twice as large`);
  await letters(page, 1);
  if (!shots) return;
  for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
    await page.setViewportSize(size);
    await part?.scrollIntoViewIfNeeded();
    if (part) await part.evaluate((element) => element.scrollIntoView({ block: 'start' }));
    await page.waitForTimeout(300);
    await page.screenshot({ path: `${shots}/last-check-${name}-${device}-${lang}.png` });
  }
};
const inBoth = async (page, name, go, part) => {
  for (const lang of ['am', 'en']) {
    await go(lang);
    await look(page, name, lang, part?.(lang));
  }
};
/** The worker makes the pictures of a new product. */
function work() {
  const worker = spawnSync('uv', ['run', '--no-sync', 'python', '-m', 'markx.worker', '--once'], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(worker.status === 0, `the worker pass failed: ${`${worker.stdout}${worker.stderr}`.slice(-600)}`);
}
const puts = (page, seller, listing) => page.evaluate(async ([id, more]) => {
  const csrf = decodeURIComponent((document.cookie.split('; ').find((c) => c.startsWith('markx_csrf=')) || '=').split('=')[1]);
  const all = (list) => list.flatMap((one) => [one, ...all(one.children ?? [])]);
  const category = all(await (await fetch('/api/v1/catalog/categories?lang=en')).json()).at(-1);
  const canvas = Object.assign(document.createElement('canvas'), { width: 400, height: 300 });
  canvas.getContext('2d').fillRect(40, 40, 200, 120);
  const form = new FormData();
  form.append('listing', JSON.stringify({ category_id: category.id, description_en: 'Made up for the demo.', condition: 'new', handmade: false, accepts_banned_list: true, ...more }));
  form.append('photos', await new Promise((resolve) => canvas.toBlob(resolve, 'image/png')), 'photo.png');
  const answer = await fetch(`/api/v1/seller/${id}/listings?lang=en`, { method: 'POST', body: form, headers: { 'X-MarkX-Client': 'web', 'X-CSRF-Token': csrf } });
  return { status: answer.status, body: await answer.json() };
}, [seller, listing]);

const DEAR = `Made up and dear ${RUN}`;
const SHOES = `Made up shoes ${RUN}`;
const shop = await open('a shop');
await shop.goto(`${BASE}/en/sign-in`);
await signIn(shop, SHOPS['merkato-mobile']);
await shop.waitForURL((url) => !url.pathname.includes('sign-in'));
const asShop = caller(shop);
const sellerId = (await done(asShop('GET', '/api/v1/me'), 'the shop')).sellers.find((one) => one.store_slug === 'merkato-mobile').seller_id;
const dear = await done(puts(shop, sellerId, { title_en: DEAR, price_santim: 6_000_000, quantity: 2 }), 'the dear one');
const shoes = await done(puts(shop, sellerId, { title_en: SHOES, price_santim: 90_000, differs_in: [{ kind: 'size' }], choices: [{ words: ['40'], quantity: 2 }, { words: ['41'], quantity: 2 }] }), 'the shoes');
work();

// 1. Above what somebody new may order for.
const buyer = await open('a buyer');
// Somebody new: that is who the limit holds (D-108).
await buyer.goto(`${BASE}/en/register`);
await buyer.getByLabel('Your name').fill('Last Check (DEMO)');
await buyer.locator('input[name=email]').fill(`last.check.${RUN}@example.com`);
await buyer.locator('input[name=password]').fill('a made-up journey password');
await buyer.getByRole('main').getByRole('button', { name: 'Create account', exact: true }).tap();
await buyer.waitForURL((url) => url.pathname === '/en/account');
const asBuyer = caller(buyer);
// Before anything is typed, and with the way to more where Telegram is there (D-215).
const above = (page) => page.getByRole('main').locator('[data-room]');
const forTheShop = (page) => page.getByRole('main').locator('[data-above-new-buyers]');
await inBoth(buyer, 'product', async (lang) => {
  await buyer.goto(`${BASE}/${lang}/p/${dear.slug}`);
  await above(buyer).waitFor();
}, () => above(buyer));
await buyer.goto(`${BASE}/en/p/${shoes.slug}`);
await buyer.getByRole('heading', { name: SHOES }).waitFor();
expect(!(await above(buyer).count()), 'what costs little says it too');
await done(asBuyer('PUT', `/api/v1/cart/items/${dear.offer_id}`, { quantity: 1 }), 'the cart');
await inBoth(buyer, 'cart', async (lang) => {
  await buyer.goto(`${BASE}/${lang}/cart`);
  await above(buyer).waitFor();
});
await inBoth(buyer, 'checkout', async (lang) => {
  await buyer.goto(`${BASE}/${lang}/checkout`);
  await above(buyer).waitFor();
});
await inBoth(shop, 'shop-product', async (lang) => {
  await shop.goto(`${BASE}/${lang}/seller/${sellerId}/listings/${dear.product_id}`);
  await forTheShop(shop).waitFor();
});
await shop.goto(`${BASE}/en/p/${dear.slug}`);
await shop.getByRole('heading', { name: DEAR }).waitFor();
expect(!(await above(shop).count()), 'an account with a confirmed number reads the limit of one without');
console.log('1 what is too dear for a first order says so before anybody fills in an address');

// 2. From the form for one product to the posts of a channel.
await inBoth(shop, 'new-product', async (lang) => {
  await shop.goto(`${BASE}/${lang}/seller/${sellerId}/listings/new`);
  await shop.locator('[data-to-posts]').waitFor();
});
await shop.locator('[data-to-posts] a').tap();
await shop.waitForURL((url) => url.pathname.endsWith('/posts'));
console.log('2 the form for one product leads to the posts of the channel');

// 3. Which size it is, in both lists of orders.
await done(asBuyer('DELETE', `/api/v1/cart/items/${dear.offer_id}`), 'the cart without the dear one');
const size = (shoes.choices ?? []).find((one) => one.words.includes('41'));
expect(size, `no size 41: ${JSON.stringify(shoes)}`);
await done(asBuyer('PUT', `/api/v1/cart/items/${size.offer_id}`, { quantity: 1 }), 'the shoes');
const area = (await done(asBuyer('GET', '/api/v1/delivery/zones'), 'the places')).find((one) => one.code === 'bole').areas[0];
const address = await done(asBuyer('POST', '/api/v1/me/addresses', { recipient_name: 'Demo Buyer', phone: '0911234567', delivery_area_id: area.id, landmark: 'The green gate' }), 'the address');
const deliveries = [{ store_slug: 'merkato-mobile', method: 'seller_rider' }];
const quote = await done(asBuyer('POST', '/api/v1/checkout/quote?lang=en', { address_id: address.id, deliveries }), 'the price');
const order = await done(asBuyer('POST', '/api/v1/checkout?lang=en', { address_id: address.id, deliveries, payment_method: 'cash', expected_total_santim: quote.grand_total_santim, idempotency_key: `last-check-${RUN}-${Date.now()}` }), 'the order');
const says = async (page, lang, path) => {
  await page.goto(`${BASE}/${lang}${path}`);
  const line = page.getByRole('main').getByRole('listitem').filter({ hasText: order.code });
  await line.first().waitFor();
  expect((await line.first().innerText()).includes('41'), `${path} (${lang}) does not say the size: ${await line.first().innerText()}`);
};
await inBoth(shop, 'shop-orders', (lang) => says(shop, lang, `/seller/${sellerId}/orders`));
await inBoth(buyer, 'orders', (lang) => says(buyer, lang, '/orders'));
console.log('3 both lists of orders say which size it is');

// 4. "Today".
const part = order.seller_orders[0].id;
for (const step of ['confirm', 'ready', 'dispatch']) await done(asShop('POST', `/api/v1/seller/${sellerId}/orders/${part}/${step}`, {}), step);
const code = (await done(asBuyer('GET', `/api/v1/me/orders/${order.id}`), 'the code')).seller_orders[0].handover_code;
await done(asShop('POST', `/api/v1/seller/${sellerId}/orders/${part}/handover`, { code }), 'handed over');
await done(asBuyer('POST', `/api/v1/me/orders/${order.id}/seller-orders/${part}/problem`, { problem_type: 'wrong_item', description: 'It is too small.', wish: 'another_piece' }), 'a problem');
const staff = await open('staff');
await signInStaff(staff, process.env.MARKX_DEMO_TOTP_SECRET);
await inBoth(staff, 'today', async (lang) => {
  await staff.goto(`${BASE}/${lang}/admin`);
  await staff.locator('[data-being-settled]').waitFor();
});
console.log('4 "Today" says how many problems shops and buyers settle themselves');

await browser.close();
nothingElseWentWrong([]);
console.log('the last check: passed');
