// A shop's own listing, made to order (D-114), in a real browser on a 360 px
// phone, against a running API (8000) and web app (3000) filled by
// scripts/seed_demo.py (DEMO data):
//
//   node e2e/own-listing.mjs [screenshot-folder]
//
// A demo shop (Merkato Mobile) lists an item that is not in the catalogue,
// made to order, from its phone: a photo, a title, a category, the
// condition, a description, a price, "made to order" with the days it
// needs, the ways to deliver it, and the list of things never sold,
// confirmed before the button. The listing is live at once. One worker
// pass prepares its photo (on a laptop the worker runs only when started).
// A visitor finds it in search, opens its page (the shop's own photo, "Sold
// only by", "Made to order"), adds it with a note saying what they want,
// and orders it as a guest, delivered to the door. The shop reads the note
// on its order page and accepts the order with the day it will be ready;
// the guest's tracking link shows that day. The new pages are checked by
// axe in English and Amharic, and none is wider than the phone.
//
// Each run lists one new item (a random number in its title) and leaves it
// live with one guest order accepted. A guest order counts against no
// account, so no other journey's buyer is affected.
import { spawnSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { mkdirSync } from 'node:fs';
import { createRequire } from 'node:module';
import { join } from 'node:path';

import { checkAccessibility } from './a11y.mjs';
import { choosePlace } from './place.mjs';
import { BRAND, SHORT } from './name.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const BASE = process.env.MARKX_WEB_ORIGIN || 'http://localhost:3000';
const SHOTS = process.argv[2] || '.';
mkdirSync(SHOTS, { recursive: true });
const SHOP_PHONE = '0911000901'; // Merkato Mobile
const RUN = String(randomInt(100000, 1000000));
const TITLE = `Custom leather wallet ${RUN}`;
const NOTE = 'Black leather, the letters A.B. on the front';
const DAYS = 5;
// A 120 x 90 PNG: the "photo" of the wallet.
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAHgAAABaCAIAAAD8YgW4AAAA4UlEQVR4nO3QQRHAIADAMEDIdCIRWVOx8liioNf57DP43rod8BdGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjL6p6AhINcwbMAAAAAElFTkSuQmCC', 'base64');

function expect(condition, message) {
  if (!condition) throw new Error(message);
}

function caller(page) {
  return (method, path, body) => page.evaluate(async ([m, p, b]) => {
    const csrf = decodeURIComponent((document.cookie.split('; ').find((c) => c.startsWith('markx_csrf=')) || '=').split('=')[1]);
    const r = await fetch(p, { method: m, cache: 'no-store', headers: { 'Content-Type': 'application/json', 'X-MarkX-Client': 'web', 'X-CSRF-Token': csrf }, body: b ? JSON.stringify(b) : undefined });
    return { status: r.status, body: await r.json().catch(() => null) };
  }, [method, path, body]);
}

async function signInByCode(page, phone) {
  await page.goto(`${BASE}/en/sign-in`);
  const call = caller(page);
  const asked = await call('POST', '/api/v1/auth/otp/request', { phone, language: 'en' });
  expect(asked.status === 200 || asked.status === 202, `code for ${phone}: ${asked.status} ${JSON.stringify(asked.body)}`);
  const inbox = (await call('GET', `/api/v1/dev/sms-inbox?phone=${phone}`)).body;
  const verified = await call('POST', '/api/v1/auth/otp/verify', { phone, code: inbox.at(-1).text.match(/\b\d{6}\b/)[0] });
  expect(verified.status === 200, `sign-in ${phone}: ${verified.status}`);
  return call;
}

async function fits(page, label) {
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(wide <= 0, `${label} is ${wide}px wider than the screen`);
}

/** The day `days` from today in Addis Ababa (UTC+3), as YYYY-MM-DD. */
function addisDay(days) {
  return new Date(Date.now() + 3 * 3_600_000 + days * 86_400_000).toISOString().slice(0, 10);
}

/** A day as the site shows it in English (src/lib/format.ts, formatDate). */
function shownDay(day) {
  const [y, m, d] = day.split('-').map(Number);
  return new Intl.DateTimeFormat('en-GB', { timeZone: 'UTC', dateStyle: 'medium' }).format(new Date(Date.UTC(y, m - 1, d, 12)));
}

const browser = await chromium.launch();
const errors = [];
const watch = (page, who) => page.on('console', (m) => { if (m.type() === 'error' && !/_rsc=|404 \(Not Found\)/.test(m.text())) errors.push(`${who}: ${m.text().slice(0, 120)}`); });
const phone = { viewport: { width: 360, height: 800 } };
try {
  // 1. The shop signs in on its phone and opens its listings.
  const shop = await (await browser.newContext(phone)).newPage();
  watch(shop, 'shop');
  const asShop = await signInByCode(shop, SHOP_PHONE);
  const sellerId = (await asShop('GET', '/api/v1/me')).body.sellers?.find((m) => m.store_slug === 'merkato-mobile')?.seller_id;
  expect(sellerId, 'the demo shop Merkato Mobile');
  await shop.goto(`${BASE}/en/seller/${sellerId}/listings`);
  await shop.getByRole('heading', { name: 'My listings', level: 1 }).waitFor();
  await checkAccessibility(shop, 'the shop\'s listings (en)');
  await fits(shop, 'the shop\'s listings');
  await shop.getByRole('link', { name: 'List an item' }).first().click();
  await shop.waitForURL(/\/listings\/new$/);
  await shop.getByRole('heading', { name: 'List an item', level: 1 }).waitFor();
  await checkAccessibility(shop, 'a new listing, empty (en)');
  await fits(shop, 'a new listing');
  console.log('1 the shop opens "List an item" on its phone');

  // 2. A few steps: photo, what it is, price and "made to order", delivery,
  // and the list of things never sold, confirmed before the button.
  await shop.setInputFiles('input[name=photos]', { name: 'wallet.png', mimeType: 'image/png', buffer: PNG });
  await shop.getByLabel('Title', { exact: true }).fill(TITLE);
  // A wrapped dropdown's name includes its chosen option, so it is found by
  // its field name, as in the other journeys.
  await shop.locator('select[name=category_id]').selectOption({ label: 'Handmade and crafts' });
  await shop.getByLabel('Handmade', { exact: true }).check();
  await shop.getByLabel('Description', { exact: true }).fill('A slim wallet, cut and stitched by hand. Tell us the colour and the letters you want.');
  await shop.getByLabel('Price in birr').fill('850');
  await shop.getByLabel('Made to order', { exact: true }).check();
  await shop.getByLabel('Days you need to make one (1 to 90)').fill(String(DAYS));
  await shop.getByLabel('Your own rider delivers').check();
  const banned = shop.getByRole('region', { name: `Never sold on ${BRAND}` });
  for (const thing of ['Weapons', 'Drugs', 'Protected wildlife']) await banned.getByText(thing, { exact: false }).first().waitFor();
  await shop.getByLabel(`I have read the list of things never sold on ${BRAND}, and this item is not one of them.`).check();
  await checkAccessibility(shop, 'a new listing, filled in (en)');
  await shop.screenshot({ path: join(SHOTS, 'listing-form-en.png'), fullPage: true });
  await shop.getByRole('button', { name: 'Publish listing' }).click();
  const live = shop.getByText('Your listing is live.');
  const refused = shop.locator('main [role=alert]');
  await live.or(refused).first().waitFor({ timeout: 30_000 });
  if (await refused.count()) throw new Error(`the listing was refused: ${await refused.first().innerText()}`);
  const productId = shop.url().match(/\/listings\/([0-9a-f-]{36})\?created=1$/)?.[1];
  expect(productId, `the listing's page: ${shop.url()}`);
  await checkAccessibility(shop, 'the new listing (en)');
  await fits(shop, 'the new listing');
  console.log(`2 "${TITLE}" listed: made to order in ${DAYS} days, live at once`);

  // 3. One worker pass prepares the photo and the search documents.
  const worker = spawnSync('uv', ['run', 'python', '-m', 'markx.worker', '--once'], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(worker.status === 0, `the worker pass failed: ${`${worker.stdout}${worker.stderr}`.slice(-600)}`);
  const listing = (await asShop('GET', `/api/v1/seller/${sellerId}/listings/${productId}?lang=en`)).body;
  expect(listing.shown_to_buyers === true && listing.made_to_order_days === DAYS && listing.offer_status === 'active', `the listing after the worker pass: ${JSON.stringify(listing)}`);
  console.log('3 one worker pass: the photo is ready, the listing is shown to buyers');

  // 4. A visitor finds it in search and opens it: the shop's own photo.
  const guest = await (await browser.newContext(phone)).newPage();
  watch(guest, 'guest');
  await guest.goto(`${BASE}/en/search?q=${encodeURIComponent(TITLE)}`);
  await guest.getByRole('link', { name: TITLE }).first().click();
  await guest.waitForURL(new RegExp(`/en/p/${listing.slug}`));
  await guest.getByRole('heading', { name: TITLE, level: 1 }).waitFor();
  await guest.getByText('Sold only by Merkato Mobile').first().waitFor();
  await guest.getByText(`Made to order: ready about ${DAYS} days after the shop confirms.`).first().waitFor();
  const photo = await guest.locator('main img').first().evaluate((img) => img.complete && img.naturalWidth > 0);
  expect(photo, 'the listing page shows no photo');
  await checkAccessibility(guest, 'the listing\'s page (en)');
  await fits(guest, 'the listing\'s page');
  await guest.screenshot({ path: join(SHOTS, 'listing-page-en.png'), fullPage: true });
  console.log('4 found in search; its page shows the shop\'s photo and "made to order"');

  // 5. Added with a note saying what to make; then ordered as a guest.
  await guest.getByLabel('What do you want made? Size, colour, text…').fill(NOTE);
  await guest.getByRole('button', { name: 'Add to cart' }).click();
  await guest.getByText('Added to your cart').waitFor();
  await guest.goto(`${BASE}/en/cart`);
  await guest.getByText(`Made to order · about ${DAYS} days`).first().waitFor();
  expect(await guest.getByLabel('Your note to the shop').inputValue() === NOTE, 'the cart does not keep the note');
  await checkAccessibility(guest, 'the cart with an item made to order (en)');
  await fits(guest, 'the cart');
  await guest.getByRole('link', { name: 'Continue to checkout' }).click();
  await guest.waitForURL(/\/en\/sign-in/);
  await guest.getByRole('link', { name: 'Order as a guest' }).click();
  await guest.waitForURL(/\/en\/checkout\/guest$/);
  await guest.fill('input[name=recipient]', 'Journey Guest Hana');
  await guest.fill('input[name=phone]', `0911${String(randomInt(0, 1_000_000)).padStart(6, '0')}`);
  await choosePlace(guest, 'Bole Medhanialem');
  await guest.fill('input[name=landmark]', 'Beside the journey test kiosk, red door');
  await guest.getByRole('button', { name: 'Review' }).click();
  await guest.getByText('Grand total').waitFor();
  await guest.getByRole('button', { name: 'Place order' }).click();
  const placed = guest.getByRole('heading', { name: new RegExp(String.raw`Your order ${SHORT}-[A-Z0-9]{6} is placed\.`) });
  const refusal = guest.locator('main [role=alert]');
  await placed.or(refusal).first().waitFor();
  if (await refusal.count()) throw new Error(`the guest order was refused: ${await refusal.first().innerText()}`);
  const code = (await placed.innerText()).match(new RegExp(String.raw`${SHORT}-[A-Z0-9]{6}`))[0];
  const link = await guest.locator('[data-guest-link]').innerText();
  console.log(`5 ${code} placed by a guest with the note "${NOTE}"`);

  // 6. The shop reads the note and accepts with the day it will be ready.
  const rows = (await asShop('GET', `/api/v1/seller/${sellerId}/orders`)).body;
  const part = rows.find((row) => row.order_code === code);
  expect(part, `the shop's order ${code}`);
  await shop.goto(`${BASE}/en/seller/${sellerId}/orders/${part.id}`);
  await shop.getByText(`The buyer's note: ${NOTE}`).first().waitFor();
  await checkAccessibility(shop, 'the shop\'s order with an item made to order (en)');
  await fits(shop, 'the shop\'s order page');
  const readyBy = addisDay(DAYS);
  await shop.getByRole('button', { name: 'Accept the order' }).first().click();
  const form = shop.locator('form', { has: shop.locator('input[name=ready_by]') });
  await form.getByText('This order has an item made to order: say the day it will be ready. The buyer sees it.').waitFor();
  await form.locator('input[name=ready_by]').fill(readyBy);
  await checkAccessibility(shop, 'accepting with the ready day (en)');
  await shop.screenshot({ path: join(SHOTS, 'listing-accept-en.png'), fullPage: true });
  await form.getByRole('button', { name: 'Accept the order' }).click();
  await form.waitFor({ state: 'detached' });
  const accepted = (await asShop('GET', `/api/v1/seller/${sellerId}/orders/${part.id}`)).body;
  expect(accepted.status === 'confirmed' && accepted.ready_by === readyBy, `the shop's order after accepting: ${accepted.status} ${accepted.ready_by}`);
  expect(accepted.items.some((item) => item.buyer_note === NOTE), 'the order line lost the note');
  console.log(`6 the shop read the note and accepted: ready by ${readyBy}`);

  // 7. The guest's link shows the day and the note.
  await guest.goto(link);
  await guest.getByText(`Ready by ${shownDay(readyBy)}`).first().waitFor();
  await guest.getByText(`Note to the shop: ${NOTE}`).first().waitFor();
  await checkAccessibility(guest, 'the guest\'s tracking page with the ready day (en)');
  await fits(guest, 'the guest\'s tracking page');
  await guest.screenshot({ path: join(SHOTS, 'listing-ready-by-en.png'), fullPage: true });
  console.log('7 the guest\'s link shows the ready day and the note');

  // 8. The same pages in Amharic.
  for (const path of [`/am/seller/${sellerId}/listings`, `/am/seller/${sellerId}/listings/new`, `/am/seller/${sellerId}/listings/${productId}`, `/am/seller/${sellerId}/orders/${part.id}`]) {
    await shop.goto(`${BASE}${path}`);
    await checkAccessibility(shop, `${path}`);
    await fits(shop, path);
  }
  for (const path of [`/am/p/${listing.slug}`, '/am/banned-items', link.replace('/en/track/', '/am/track/').replace(BASE, '')]) {
    await guest.goto(`${BASE}${path}`);
    await checkAccessibility(guest, path.split('?')[0]);
    await fits(guest, path.split('?')[0]);
  }
  await guest.screenshot({ path: join(SHOTS, 'listing-tracking-am.png'), fullPage: true });
  console.log('8 the same pages in Amharic');

  expect(errors.length === 0, `console errors: ${errors.join(' | ')}`);
} finally {
  await browser.close();
}
