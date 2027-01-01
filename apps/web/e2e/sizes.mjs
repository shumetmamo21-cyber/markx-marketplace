// One product in several sizes and colours (D-209), on a 360-pixel phone in a real browser against a
// running API (8000) and web app (3000) filled by scripts/seed_demo.py (DEMO data):
//
//   node e2e/sizes.mjs [screenshot-folder]
//
// 1. A shop lists shoes: one question, the usual sizes and colours pressed, one number for all of them, one
//    choice that it never has, one with a price of its own, and a photo for each colour.
// 2. It counts them on the product's own page and on its list, with a press for each pair.
// 3. A buyer sees one product, presses "Add to cart" too early and is led to the choice; what is sold out
//    cannot be chosen; the photo follows the colour; the cart and the order say which one it is.
// 4. A product that was there before gets sizes, and a cart from before asks for one.
// 5. The shoes do not fit: the buyer says which size would, the shop offers it, and the page says it.
// Every page in English and in Amharic, by axe, no wider than the phone, also with letters twice as large.
import { spawnSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { createRequire } from 'node:module';

import { messages } from './name.mjs';
import { accessible, BASE, caller, expect, fits, letters, main, nothingElseWentWrong, PHONE, SHOPS, signIn, watch } from './phone.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const WORDS = { en: messages('en'), am: messages('am') };
const s = WORDS.en.sizes;
const fill = (text, values) => text.replace(/\{(\w+)\}/g, (_, key) => values[key]);
const RUN = `${randomInt(1e5, 1e6)}`;
const TITLE = `Walking shoes ${RUN}`;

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
    await page.screenshot({ path: `${shots}/sizes-${name}-${device}-${lang}.png` });
  }
};
const inBoth = async (page, name, go, part) => {
  for (const lang of ['am', 'en']) {
    await go(lang);
    await look(page, name, lang, part?.(lang));
  }
};
/** A picture of one colour, drawn by the browser itself. */
const picture = async (page, colour) => Buffer.from(await page.evaluate(async (fillStyle) => {
  const canvas = Object.assign(document.createElement('canvas'), { width: 400, height: 400 });
  const pen = canvas.getContext('2d');
  pen.fillStyle = '#fff'; pen.fillRect(0, 0, 400, 400);
  pen.fillStyle = fillStyle; pen.beginPath(); pen.roundRect(60, 170, 280, 110, 50); pen.fill();
  return [...new Uint8Array(await (await new Promise((go) => { canvas.toBlob(go, 'image/png'); })).arrayBuffer())];
}, colour));
function work() {
  const worker = spawnSync('uv', ['run', '--no-sync', 'python', '-m', 'markx.worker', '--once'], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(worker.status === 0, `the worker pass failed: ${`${worker.stdout}${worker.stderr}`.slice(-600)}`);
}

// 1. The form.
const shop = await open('shop');
await shop.goto(`${BASE}/en/sign-in`);
await signIn(shop, SHOPS['merkato-mobile']);
await shop.waitForURL((url) => !url.pathname.includes('sign-in'));
const asShop = caller(shop);
const sellerId = (await asShop('GET', '/api/v1/me')).body.sellers.find((one) => one.store_slug === 'merkato-mobile').seller_id;
const form = `/seller/${sellerId}/listings/new`;
await shop.goto(`${BASE}/en${form}`);
const black = await picture(shop, '#1b1b1b');
const red = await picture(shop, '#c8102e');
const chip = (word, page = shop) => page.locator('[data-sizes] label').filter({ hasText: new RegExp(`^${word}$`) });
await shop.getByLabel('Title', { exact: true }).fill(TITLE);
await shop.locator('select[name=category_id]').selectOption(await shop.locator('select[name=category_id] option').filter({ hasText: /Shoes$/ }).first().getAttribute('value'));
await shop.getByLabel('Description', { exact: true }).fill('Light shoes for every day.');
await shop.getByLabel('Price in birr').fill('2500');
await main(shop).locator('[data-sizes] label', { hasText: s.yes }).first().tap();
await shop.getByLabel(s.colour, { exact: true }).check();
for (const word of ['40', '41', '42', s.colour_black, s.colour_red]) await chip(word).tap();
await shop.getByLabel(s.all).fill('2');
await shop.getByRole('button', { name: s.put }).tap();
// 42 in red it never has; of 40 in red there is none at the moment; 42 costs more.
const count = (which) => shop.getByLabel(fill(s.countOf, { which }), { exact: true });
await count('42 · Red').fill('');
await count('40 · Red').fill('0');
const dear = shop.locator('[data-counts] li', { hasText: '42 · Black' });
await dear.locator('summary').tap();
await dear.getByLabel(fill(s.priceOf, { which: '42 · Black' })).fill('2,750');
// The form comes back from the phone with every size and number in it, in the other language too.
await inBoth(shop, 'form', async (lang) => {
  await shop.goto(`${BASE}/${lang}${form}`);
  await shop.getByText(WORDS[lang].listings.draftBack).waitFor();
  expect(await shop.locator('[data-counts] li').count() === 6, `the draft lost its sizes (${lang})`);
}, () => shop.locator('[data-sizes]'));
expect(await count('42 · Red').inputValue() === '' && await count('40 · Red').inputValue() === '0', 'the draft lost a number');
await shop.setInputFiles('input[name=photos]', [{ name: 'black.png', mimeType: 'image/png', buffer: black }, { name: 'red.png', mimeType: 'image/png', buffer: red }]);
await shop.getByLabel(new RegExp(`^${s.photoColour.replace('?', '\\?')}`)).nth(1).waitFor();
for (const [at, colour] of [[0, s.colour_black], [1, s.colour_red]]) await shop.getByLabel(new RegExp(`^${s.photoColour.replace('?', '\\?')}`)).nth(at).selectOption({ label: colour });
await accessible(shop, 'the photos with their colours (en)');
await shop.locator('input[name=banned]').check();
await shop.getByRole('button', { name: 'Publish listing' }).tap();
await shop.waitForURL(/\/listings\/[0-9a-f-]{36}\?created=1$/, { timeout: 30_000 });
const productId = shop.url().match(/listings\/([0-9a-f-]{36})/)[1];
work();
const path = `/seller/${sellerId}/listings/${productId}`;
const listing = await done(asShop('GET', `/api/v1${path}?lang=en`), 'the listing');
expect(JSON.stringify(listing.choices.map((one) => [one.label, one.on_hand, one.price_santim])) === JSON.stringify([
  ['Size 40 · Black', 2, 250_000], ['Size 40 · Red', 0, 250_000], ['Size 41 · Black', 2, 250_000], ['Size 41 · Red', 2, 250_000], ['Size 42 · Black', 2, 275_000],
]), `the sizes: ${JSON.stringify(listing.choices)}`);
expect(listing.photos.map((photo) => photo.colour).join() === 'black,red', 'the colours of the photos');
console.log('1 one question, and the shoes are there in five sizes and colours');

// 2. The counts.
const counts = (page) => page.locator('[data-size-counts]').first();
await inBoth(shop, 'counts', async (lang) => {
  await shop.goto(`${BASE}/${lang}${path}`);
  await counts(shop).waitFor();
}, () => shop.locator('section', { has: shop.locator('#listing-sizes') }));
await shop.getByRole('button', { name: fill(s.more, { which: 'Size 41 · Red' }) }).tap();
await shop.getByRole('button', { name: fill(s.less, { which: 'Size 41 · Black' }) }).tap();
await shop.getByRole('button', { name: s.saveCounts }).tap();
await shop.getByText(s.savedCounts).waitFor();
const row = (lang) => shop.locator('li', { hasText: TITLE }).filter({ has: shop.locator('input[name=price]') }).first();
await inBoth(shop, 'list', async (lang) => {
  await shop.goto(`${BASE}/${lang}/seller/${sellerId}/offers`);
  const one = row(lang).locator('summary').first();
  expect(/40 .*\(2\).*41 .*\(1\).*41 .*\(3\)/.test(await one.innerText()), `the numbers on the list: ${await one.innerText()}`);
  await one.tap();
}, row);
console.log('2 counted on its page and on the list, a press for each pair');

// 3. The buyer.
const buyer = await open('buyer');
const page = `/p/${listing.slug}`;
const word = (text) => buyer.locator('fieldset label').filter({ hasText: new RegExp(`^${text}`) });
await inBoth(buyer, 'choose', async (lang) => {
  await buyer.goto(`${BASE}/${lang}${page}`);
  await buyer.locator('fieldset').first().waitFor();
}, () => buyer.locator('h1'));
await buyer.getByText('from ETB 2,500').first().waitFor();
// From the shop's own page, and after the place was named, nobody has chosen for the buyer either.
await inBoth(buyer, 'shop-page', async (lang) => {
  await buyer.goto(`${BASE}/${lang}/s/merkato-mobile`);
}, () => buyer.locator('#shop-offers li').filter({ hasText: TITLE }));
const chosen = () => buyer.locator('fieldset input:checked').count();
await buyer.goto(`${BASE}/en/s/merkato-mobile`);
const card = buyer.locator('#shop-offers li').filter({ hasText: TITLE });
expect(/from ETB 2,500/.test(await card.innerText()), `the card on the shop's page: ${await card.innerText()}`);
await card.getByRole('link').tap();
await buyer.locator('fieldset').first().waitFor();
expect(!buyer.url().includes('variant=') && await chosen() === 0, `a size stands chosen after the shop's page: ${buyer.url()}`);
await main(buyer).locator('#delivery').locator('..').getByRole('link').first().tap();
await buyer.waitForURL(/deliver-to/);
await main(buyer).locator('input[type=search]').first().fill('Bole');
await main(buyer).locator('li').getByText('Bole').first().tap();
await buyer.waitForURL(new RegExp(`${page}`));
await buyer.locator('fieldset').first().waitFor();
expect(!buyer.url().includes('variant=') && await chosen() === 0, `a size stands chosen after the place: ${buyer.url()}`);
await buyer.getByRole('button', { name: 'Add to cart' }).tap();
await buyer.getByText(fill(s.chooseFirst, { what: s.size })).waitFor();
expect(await buyer.evaluate(() => document.activeElement?.getAttribute('type')) === 'radio', 'the keyboard does not stand at the choice');
await word('42').tap();
await word('Red').tap();
// 42 in red there is none of: the size gives way.
await buyer.getByRole('button', { name: 'Add to cart' }).tap();
await buyer.getByText(fill(s.chooseFirst, { what: s.size })).waitFor();
await word('41').tap();
await buyer.waitForFunction(() => { const strip = document.querySelector('.gallery'); return strip && Math.round(strip.scrollLeft / strip.clientWidth) === 1; }, null, { timeout: 5_000 }).catch(() => { throw new Error('the photo did not follow the colour'); });
await look(buyer, 'chosen', 'en', buyer.locator('h1'));
await buyer.getByRole('button', { name: 'Add to cart' }).tap();
await buyer.getByText('Added to your cart').waitFor();
await inBoth(buyer, 'cart', async (lang) => {
  await buyer.goto(`${BASE}/${lang}/cart`);
  await main(buyer).getByText(lang === 'en' ? 'Size 41 · Red' : 'ቁጥር 41 · ቀይ').first().waitFor();
});
console.log('3 chosen before it is ordered; the photo follows, and the cart says which one');

// 4. One that was there before gets sizes.
const shirt = await done(shop.evaluate(async ([id, title]) => {
  const csrf = decodeURIComponent((document.cookie.split('; ').find((c) => c.startsWith('markx_csrf=')) || '=').split('=')[1]);
  const all = (list) => list.flatMap((one) => [one, ...all(one.children ?? [])]);
  const category = all(await (await fetch('/api/v1/catalog/categories?lang=en')).json()).find((one) => one.slug === 'clothing');
  const canvas = Object.assign(document.createElement('canvas'), { width: 400, height: 300 });
  canvas.getContext('2d').fillRect(40, 40, 200, 120);
  const form = new FormData();
  form.append('listing', JSON.stringify({ category_id: category.id, title_en: title, description_en: 'Made up for the demo.', condition: 'new', handmade: false, price_santim: 90_000, quantity: 3, accepts_banned_list: true }));
  form.append('photos', await new Promise((resolve) => canvas.toBlob(resolve, 'image/png')), 'photo.png');
  const answer = await fetch(`/api/v1/seller/${id}/listings?lang=en`, { method: 'POST', body: form, headers: { 'X-MarkX-Client': 'web', 'X-CSRF-Token': csrf } });
  return { status: answer.status, body: await answer.json() };
}, [sellerId, `Shirt ${RUN}`]), 'a shirt in one size');
work();
const old = (await done(asShop('GET', `/api/v1/seller/${sellerId}/offers?lang=en&newest_first=true&limit=50`), 'the offers')).find((one) => one.product_id === shirt.product_id);
expect(old && !old.choices.length, `the shirt is not among the offers: ${JSON.stringify(old)}`);
{
  const asBuyer = caller(buyer);
  await done(asBuyer('PUT', `/api/v1/cart/items/${old.id}`, { quantity: 1 }), 'into the cart');
  await shop.goto(`${BASE}/en/seller/${sellerId}/listings/${old.product_id}`);
  await shop.getByRole('button', { name: s.give }).tap();
  for (const size of ['S', 'M']) await chip(size).tap();
  await shop.getByLabel(fill(s.countOf, { which: 'S' }), { exact: true }).fill('1');
  await shop.getByLabel(fill(s.countOf, { which: 'M' }), { exact: true }).fill('1');
  await shop.getByRole('button', { name: s.save }).tap();
  await shop.getByText(s.saved).waitFor();
  await inBoth(buyer, 'cart-asks', async (lang) => {
    await buyer.goto(`${BASE}/${lang}/cart`);
    await main(buyer).getByText(WORDS[lang].cart.problem_choice).waitFor();
  });
  await buyer.goto(`${BASE}/en/p/${old.product_slug}`);
  await word('M').tap();
  await buyer.getByRole('button', { name: 'Add to cart' }).tap();
  await buyer.getByText('Added to your cart').waitFor();
  const cart = await done(asBuyer('GET', '/api/v1/cart?lang=en'), 'the cart');
  const lines = cart.groups.flatMap((group) => group.items).filter((item) => item.product_slug === old.product_slug);
  expect(lines.length === 1 && lines[0].variant_label === 'Size M', `the cart: ${JSON.stringify(lines)}`);
  await done(asBuyer('DELETE', `/api/v1/cart/items/${lines[0].offer_id}`), 'out of the cart');
  console.log('4 a product that was there got sizes, and the cart from before asked for one');
}

// 5. They do not fit.
const asGuest = caller(buyer);
const zones = await done(asGuest('GET', '/api/v1/delivery/zones'), 'the places');
const area = zones.flatMap((zone) => zone.areas)[0].id;
const body = { guest: { recipient_name: 'Journey Guest', phone: `0912${RUN}`, delivery_area_id: area, landmark: 'The green gate' }, deliveries: [{ store_slug: 'merkato-mobile', method: 'seller_rider' }] };
const quote = await done(asGuest('POST', '/api/v1/checkout/guest/quote', body), 'the price');
const order = await done(asGuest('POST', '/api/v1/checkout/guest', { ...body, payment_method: 'cash', idempotency_key: `sizes-${RUN}-${Date.now()}`, expected_total_santim: quote.grand_total_santim }), 'the order');
const track = order.tracking_path.replace('/api/v1/track/', '/track/');
await buyer.goto(`${BASE}/en${track}`);
await main(buyer).getByText('Size 41 · Red').first().waitFor();
const inbox = await done(asShop('GET', `/api/v1/seller/${sellerId}/orders?lang=en&limit=5`), 'the orders');
const part = inbox.find((one) => one.order_code === order.order_code);
expect(part?.items[0].variant_label === 'Size 41 · Red', 'the shop does not read which one it is');
for (const step of ['confirm', 'ready', 'dispatch']) await done(asShop('POST', `/api/v1/seller/${sellerId}/orders/${part.id}/${step}`, {}), step);
const code = (await done(asGuest('GET', order.tracking_path), 'the order by its link')).seller_orders[0].handover_code;
await done(asShop('POST', `/api/v1/seller/${sellerId}/orders/${part.id}/handover`, { code }), 'handed over');
await inBoth(buyer, 'does-not-fit', async (lang) => {
  await buyer.goto(`${BASE}/${lang}${track}`);
  await buyer.getByRole('button', { name: WORDS[lang].orders.problem }).first().tap();
  await buyer.locator('[data-report-problem] select[name=type]').selectOption('does_not_fit');
  await buyer.locator('[data-which-fits] select').selectOption({ label: lang === 'en' ? 'Size 42 · Black' : 'ቁጥር 42 · ጥቁር' });
}, () => buyer.locator('[data-report-problem]'));
await buyer.locator('textarea[name=description]').fill('They are too small.');
await buyer.locator('[data-report-problem] button[type=submit]').tap();
await buyer.locator('[data-problem=shop]').waitFor();
await main(buyer).getByText('Would fit: Size 42 · Black').waitFor();
await inBoth(shop, 'another-size', async (lang) => {
  await shop.goto(`${BASE}/${lang}/seller/${sellerId}/orders/${part.id}`);
  await shop.locator('[data-shop-answer] input[value=another_piece]').check();
  expect(/42/.test(await shop.locator('[data-which-size] select option:checked').innerText()), 'the size that was wished for does not stand there');
}, () => shop.locator('[data-problem]'));
await shop.locator('[data-shop-answer] button[type=submit]').tap();
await shop.locator('[data-problem=buyer]').waitFor();
await inBoth(buyer, 'offered', async (lang) => {
  await buyer.goto(`${BASE}/${lang}${track}`);
  await buyer.locator('[data-problem=buyer]').getByText(lang === 'en' ? 'Size 42 · Black' : 'ቁጥር 42 · ጥቁር').first().waitFor();
}, () => buyer.locator('[data-problem]'));
await buyer.locator('[data-offer] button').first().tap();
await buyer.locator('[data-problem=doing]').waitFor();
console.log('5 another size instead: wished for, offered, agreed');

nothingElseWentWrong([]);
await browser.close();
console.log('sizes: passed');
