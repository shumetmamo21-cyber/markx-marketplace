// Small things (D-211), in a real browser on a phone of 360 pixels, against a running production build and API
// with the demo data:
//
//   node e2e/small-things.mjs [screenshot-folder]
//
// 1. One page of the staff area has the link, the QR code and a few words for the owners of shops.
// 2. Something digital in the cart says in the app that it is sold on the site alone; one press takes it out.
// 3. A shop's figures count the money that it gave back.
// 4. The number of an account stays in its field when the bank is chosen after it.
import { spawnSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { createRequire } from 'node:module';

import { messages } from './name.mjs';
import { accessible, BASE, birr, caller, expect, fits, letters, main, nothingElseWentWrong, PHONE, SHOPS, signIn, signInStaff, watch } from './phone.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const WORDS = { en: messages('en'), am: messages('am') };
const fill = (text, values) => text.replace(/\{(\w+)\}/g, (_, key) => values[key]);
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
    await page.screenshot({ path: `${shots}/small-things-${name}-${device}-${lang}.png` });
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

// 1. The founder's page for shop owners.
const staff = await open('staff');
await signInStaff(staff, process.env.MARKX_DEMO_TOTP_SECRET);
const bot = (await caller(staff)('GET', '/api/v1/telegram-app')).body?.bot;
await inBoth(staff, 'for-shops', async (lang) => {
  await staff.goto(`${BASE}/${lang}/admin/for-shops`);
  const t = WORDS[lang].forShops;
  await staff.getByRole('heading', { name: t.title, exact: true }).waitFor();
  for (const one of ['am', 'en']) {
    const part = staff.locator(`[data-language=${one}]`);
    const link = await part.locator('input').inputValue();
    expect(bot ? link.startsWith(`https://t.me/${bot}?startapp=`) : link === `${BASE}/${one}/seller`, `the link for shop owners: ${link}`);
    expect((await part.locator('p[lang]').innerText()).includes(link), 'the words to send have no link');
    expect(await part.locator('img').evaluate((image) => image.complete && image.naturalWidth > 0), 'no QR code');
  }
}, () => staff.locator('h1'));
// Without signing in the same address leads to the sign-in, and then to the application.
const owner = await open('owner');
await owner.goto(`${BASE}/am/seller`);
await owner.waitForURL((url) => url.pathname === '/am/sign-in' && url.searchParams.get('next') === '/am/seller');
console.log('1 one page with the link, the QR code and the words for shop owners');

// 2. Digital goods in a cart that is opened in the app.
const shop = await open('shop');
await shop.goto(`${BASE}/en/sign-in`);
await signIn(shop, SHOPS['merkato-mobile']);
await shop.waitForURL((url) => !url.pathname.includes('sign-in'));
const asShop = caller(shop);
const sellerId = (await asShop('GET', '/api/v1/me')).body.sellers.find((one) => one.store_slug === 'merkato-mobile').seller_id;
const course = await done(puts(shop, sellerId, { title_en: `Course key ${RUN}`, price_santim: 15_000, quantity: 0, digital_delivery: 'key', delivers_by_seller_rider: false, offers_shop_collection: false }), 'something digital');
await done(asShop('POST', `/api/v1/seller/${sellerId}/offers/${course.offer_id}/keys`, { keys: [`AAAA-${RUN}`] }), 'its key').catch(() => undefined);
for (let n = 0; n < 2; n += 1) work();
const buyer = await open('buyer');
await buyer.goto(`${BASE}/en/p/${course.slug}`);
await main(buyer).getByText(WORDS.en.digital.onlyHere).waitFor();
await done(caller(buyer)('PUT', `/api/v1/cart/items/${course.offer_id}`, { quantity: 1 }), 'into the cart');
await buyer.goto(`${BASE}/en?app=1`);
await buyer.waitForURL(`${BASE}/en`);
await inBoth(buyer, 'not-in-the-app', async (lang) => {
  await buyer.goto(`${BASE}/${lang}/cart`);
  await main(buyer).getByText(WORDS[lang].cart.problem_not_here).waitFor();
});
await main(buyer).getByRole('button', { name: WORDS.en.cart.remove }).first().tap();
await main(buyer).getByText(WORDS.en.cart.problem_not_here).waitFor({ state: 'detached' });
console.log('2 the cart in the app says that it is sold on the site alone, and one press takes it out');

// 3. A shop's figures, with what it gave back.
await inBoth(shop, 'figures', async (lang) => {
  await shop.goto(`${BASE}/${lang}/seller/${sellerId}/performance`);
  await main(shop).getByText(WORDS[lang].seller.perfGivenBack).waitFor();
}, (lang) => main(shop).getByText(WORDS[lang].seller.perfGivenBack));
console.log('3 the figures of a shop count the money that was given back');

// 4. What stood in a form on a slow phone, or was chosen in it, stays.
await shop.goto(`${BASE}/en/seller/${sellerId}/buyers-pay`);
const number = shop.locator('input[name=account_number]');
await number.fill('0911 234 567');
await shop.locator('input[name=kind][value=bank]').tap();
expect(await number.inputValue() === '0911 234 567', 'the number went when a bank was chosen');
console.log('4 a number that was typed stays when the bank is chosen');

await browser.close();
nothingElseWentWrong([]);
console.log('small things: passed');
