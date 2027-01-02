// A digital item (D-115), in a real browser on a 360 px phone, against a
// running API (8000) and web app (3000) filled by scripts/seed_demo.py (DEMO
// data):
//
//   node e2e/digital-download.mjs [screenshot-folder]
//
// A demo shop (Merkato Mobile) lists a digital photo from its phone: a
// cover photo for buyers to see, a title, a category, a price, and the
// photo it sells as a file MarkX keeps, with the list of things never sold
// confirmed. The listing is live at once; one worker pass prepares its cover
// photo. A visitor finds it, but as a guest is told a digital item needs an
// account. A new buyer signs in, adds it (one copy), checks out with no
// address and no cash, reads the digital notice and orders it. The buyer's
// order page says not to pay before the shop confirms. The shop's owner
// writes where buyers pay, without which the order cannot be accepted, and
// accepts; the buyer is told where to pay and the name to look for, says "I
// have paid" with the payment's reference, and the shop reads it (D-132; what
// happens when the shop does not answer: digital-paying.mjs). The shop records
// the payment, which releases the photo at once. The buyer downloads it and gets exactly the
// bytes the shop sold. The same download link refuses anyone else, signed
// in or not. The new pages are checked by axe in English and Amharic, and
// none is wider than the phone.
//
// Each run lists one new item (a random number in its title) and signs in
// one new buyer (a random phone number), so no other journey is affected.
import { spawnSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { mkdirSync, readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { join } from 'node:path';
import { deflateSync } from 'node:zlib';

import { checkAccessibility } from './a11y.mjs';
import { A_BRAND, BRAND } from './name.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const BASE = process.env.MARKX_WEB_ORIGIN || 'http://localhost:3000';
const SHOTS = process.argv[2] || '.';
mkdirSync(SHOTS, { recursive: true });
const SHOP_PHONE = '0911000901'; // Merkato Mobile
const RUN = String(randomInt(100000, 1000000));
const BUYER_PHONE = `0916${String(randomInt(0, 1_000_000)).padStart(6, '0')}`;
const TITLE = `Entoto sunrise photo ${RUN}`;
const PRICE = 150;
// A made-up number for the demo shop: nobody pays anything to it.
const NUMBER = '0911 000 999';
// The founder's green for every positive action (D-113, src/lib/theme.ts).
const GREEN = 'rgb(17, 105, 78)';
// A 120 x 90 PNG: the cover photo buyers see on the listing.
const COVER = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAHgAAABaCAIAAAD8YgW4AAAA4UlEQVR4nO3QQRHAIADAMEDIdCIRWVOx8liioNf57DP43rod8BdGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjL6p6AhINcwbMAAAAAElFTkSuQmCC', 'base64');

/** A PNG of one colour with a comment, made here so each run sells its own bytes. */
function png(width, height, [r, g, b], comment) {
  const crcTable = Array.from({ length: 256 }, (_, n) => {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    return c >>> 0;
  });
  const crc32 = (bytes) => {
    let crc = 0xffffffff;
    for (const byte of bytes) crc = crcTable[(crc ^ byte) & 0xff] ^ (crc >>> 8);
    return (crc ^ 0xffffffff) >>> 0;
  };
  const chunk = (type, data) => {
    const body = Buffer.concat([Buffer.from(type, 'ascii'), data]);
    const length = Buffer.alloc(4);
    length.writeUInt32BE(data.length);
    const crc = Buffer.alloc(4);
    crc.writeUInt32BE(crc32(body));
    return Buffer.concat([length, body, crc]);
  };
  const header = Buffer.alloc(13);
  header.writeUInt32BE(width, 0);
  header.writeUInt32BE(height, 4);
  header[8] = 8; // 8 bits a sample
  header[9] = 2; // red, green, blue
  const row = Buffer.alloc(1 + width * 3);
  for (let x = 0; x < width; x++) row.set([r, g, b], 1 + x * 3);
  const pixels = deflateSync(Buffer.concat(Array.from({ length: height }, () => row)));
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk('IHDR', header),
    chunk('tEXt', Buffer.from(`Comment\0${comment}`, 'latin1')),
    chunk('IDAT', pixels),
    chunk('IEND', Buffer.alloc(0)),
  ]);
}

// The photo the shop sells: kept privately by MarkX, given only to its buyer.
const PHOTO = png(640, 427, [236, 160, 64], `Entoto sunrise, run ${RUN}`);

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

async function green(button, label) {
  const fill = await button.evaluate((el) => getComputedStyle(el).backgroundColor);
  expect(fill === GREEN, `${label} is ${fill}, not the founder's green`);
}

async function fits(page, label) {
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(wide <= 0, `${label} is ${wide}px wider than the screen`);
}

const browser = await chromium.launch();
const errors = [];
const watch = (page, who) => page.on('console', (m) => { if (m.type() === 'error' && !/_rsc=|404 \(Not Found\)/.test(m.text())) errors.push(`${who}: ${m.text().slice(0, 120)}`); });
const phone = { viewport: { width: 360, height: 800 } };
try {
  // 1. The shop lists a digital photo from its phone.
  const shop = await (await browser.newContext(phone)).newPage();
  watch(shop, 'shop');
  const asShop = await signInByCode(shop, SHOP_PHONE);
  const sellerId = (await asShop('GET', '/api/v1/me')).body.sellers?.find((m) => m.store_slug === 'merkato-mobile')?.seller_id;
  expect(sellerId, 'the demo shop Merkato Mobile');
  await shop.goto(`${BASE}/en/seller/${sellerId}/listings/new`);
  await shop.getByRole('heading', { name: 'List an item', level: 1 }).waitFor();
  await shop.getByLabel('A digital item', { exact: true }).check();
  await shop.getByText(`Nothing is carried: the buyer gets it on ${BRAND} once you record their payment.`).waitFor();
  // Nothing of a carried item is asked: no condition, no stock, no delivery.
  for (const field of ['select[name=condition]', 'input[name=quantity]', 'input[name=sold]', 'input[name=rider]', 'input[name=collection]']) {
    expect(await shop.locator(field).count() === 0, `a digital item still asks for ${field}`);
  }
  await shop.setInputFiles('input[name=photos]', { name: 'cover.png', mimeType: 'image/png', buffer: COVER });
  await shop.getByLabel('Title', { exact: true }).fill(TITLE);
  await shop.locator('select[name=category_id]').selectOption({ label: '— Photos and art' });
  await shop.getByLabel('Description', { exact: true }).fill('A sunrise over Addis Ababa from Entoto, 640 by 427 pixels, for your wall or your phone.');
  await shop.getByLabel('Price in birr').fill(String(PRICE));
  await shop.getByLabel(`A file ${BRAND} keeps`).check();
  await shop.setInputFiles('input[name=digital_file]', { name: 'entoto-sunrise.png', mimeType: 'image/png', buffer: PHOTO });
  const steps = shop.getByRole('region', { name: 'How a digital order works' });
  await steps.getByText('Once the money is in your account, you record the payment on the order.').waitFor();
  await shop.getByText(`${BRAND} never keeps program files or archives`, { exact: false }).first().waitFor();
  await shop.getByLabel(`I have read the list of things never sold on ${BRAND}, and this item is not one of them.`).check();
  await checkAccessibility(shop, 'a new digital listing, filled in (en)');
  await fits(shop, 'a new digital listing');
  await shop.screenshot({ path: join(SHOTS, 'digital-listing-form-en.png'), fullPage: true });
  await shop.getByRole('button', { name: 'Publish listing' }).click();
  const live = shop.getByText('Your listing is live.');
  const refused = shop.locator('main [role=alert]');
  await live.or(refused).first().waitFor({ timeout: 60_000 });
  if (await refused.count()) throw new Error(`the listing or its file was refused: ${await refused.first().innerText()}`);
  const productId = shop.url().match(/\/listings\/([0-9a-f-]{36})\?created=1$/)?.[1];
  expect(productId, `the listing's page: ${shop.url()}`);
  await shop.getByText(`Now selling: entoto-sunrise.png`, { exact: false }).waitFor();
  await checkAccessibility(shop, 'the new digital listing (en)');
  await fits(shop, 'the new digital listing');
  console.log(`1 "${TITLE}" listed as a digital file, live at once`);

  // 2. One worker pass prepares the cover photo and the search documents.
  const worker = spawnSync('uv', ['run', 'python', '-m', 'markx.worker', '--once'], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(worker.status === 0, `the worker pass failed: ${`${worker.stdout}${worker.stderr}`.slice(-600)}`);
  const listing = (await asShop('GET', `/api/v1/seller/${sellerId}/listings/${productId}?lang=en`)).body;
  expect(
    listing.shown_to_buyers === true && listing.digital_delivery === 'file' && listing.digital_file?.size_bytes === PHOTO.length && listing.offer_status === 'active',
    `the listing after the worker pass: ${JSON.stringify(listing)}`,
  );
  console.log(`2 one worker pass: shown to buyers, selling ${listing.digital_file.file_name} (${PHOTO.length} bytes)`);

  // 3. A visitor finds it; as a guest, a digital item cannot be ordered.
  const guestContext = await browser.newContext(phone);
  const guest = await guestContext.newPage();
  watch(guest, 'guest');
  await guest.goto(`${BASE}/en/search?q=${encodeURIComponent(TITLE)}`);
  await guest.getByRole('link', { name: TITLE }).first().click();
  await guest.waitForURL(new RegExp(`/en/p/${listing.slug}`));
  await guest.getByRole('heading', { name: TITLE, level: 1 }).waitFor();
  await guest.getByText(`You get it on ${BRAND}: no delivery and no address.`).first().waitFor();
  await guest.getByRole('region', { name: 'How buying a digital item works' }).waitFor();
  const cover = await guest.locator('main img').first().evaluate((img) => img.complete && img.naturalWidth > 0);
  expect(cover, 'the digital listing\'s page shows no photo');
  await checkAccessibility(guest, 'a digital item\'s page (en)');
  await fits(guest, 'a digital item\'s page');
  await guest.screenshot({ path: join(SHOTS, 'digital-product-en.png'), fullPage: true });
  await guest.getByRole('button', { name: 'Add to cart' }).click();
  await guest.getByText('Added to your cart').waitFor();
  await guest.goto(`${BASE}/en/checkout/guest`);
  await guest.getByRole('heading', { name: `Digital items need ${A_BRAND} account` }).waitFor();
  expect(await guest.locator('input[name=recipient]').count() === 0, 'a guest is asked for details for a digital item');
  await checkAccessibility(guest, 'a guest with a digital item (en)');
  console.log('3 found in search; a guest is told a digital item needs an account');

  // 4. A new buyer signs in, adds it (one copy) and checks out: no address, no cash.
  const buyer = await (await browser.newContext(phone)).newPage();
  watch(buyer, 'buyer');
  const asBuyer = await signInByCode(buyer, BUYER_PHONE);
  await buyer.goto(`${BASE}/en/p/${listing.slug}`);
  await buyer.getByRole('button', { name: 'Add to cart' }).click();
  await buyer.getByText('Added to your cart').waitFor();
  await buyer.goto(`${BASE}/en/cart`);
  await buyer.getByText('Digital items are ordered on their own and need no address.').waitFor();
  await buyer.getByText('One copy', { exact: true }).waitFor();
  expect(await buyer.locator('main select, main [data-quantity]').count() === 0, 'a digital item offers a quantity');
  await checkAccessibility(buyer, 'a cart with a digital item (en)');
  await fits(buyer, 'a cart with a digital item');
  await buyer.getByRole('link', { name: 'Continue to checkout' }).click();
  await buyer.waitForURL(/\/en\/checkout$/);
  await buyer.getByRole('heading', { name: '1. Nothing to deliver' }).waitFor();
  expect(await buyer.getByLabel('Cash at the door').count() === 0, 'cash is offered for a digital item');
  expect(await buyer.getByLabel('telebirr', { exact: true }).isChecked(), 'telebirr is not the first choice');
  await buyer.getByRole('button', { name: 'Review' }).click();
  await buyer.getByText('This is a digital item: nothing is carried to you, so no delivery address is needed.', { exact: false }).waitFor();
  await buyer.getByText(`As soon as the shop records your payment, ${BRAND} gives you the item on your order page`, { exact: false }).waitFor();
  await checkAccessibility(buyer, 'checking out a digital item (en)');
  await fits(buyer, 'checking out a digital item');
  await buyer.screenshot({ path: join(SHOTS, 'digital-checkout-en.png'), fullPage: true });
  await buyer.getByRole('button', { name: 'Place order' }).click();
  await buyer.waitForURL(/\/en\/orders\/[0-9a-f-]{36}$/);
  const orderId = buyer.url().split('/').at(-1);
  await buyer.getByText('The shop has not confirmed your order yet. Do not pay before it does.').waitFor();
  const order = (await asBuyer('GET', `/api/v1/me/orders/${orderId}?lang=en`)).body;
  expect(order.is_digital === true && order.address?.digital === true && order.delivery_total_santim === 0, `the digital order: ${JSON.stringify(order).slice(0, 300)}`);
  console.log(`4 ${order.code} placed by a new buyer: no address, paid by telebirr, no delivery fee`);

  // 5. The shop accepts; the buyer is told to pay the shop.
  const part = (await asShop('GET', `/api/v1/seller/${sellerId}/orders`)).body.find((row) => row.order_code === order.code);
  expect(part, `the shop's order ${order.code}`);
  await shop.goto(`${BASE}/en/seller/${sellerId}/orders/${part.id}`);
  await shop.getByText('Digital item: no address and nothing to deliver.').waitFor();
  const orderPage = shop.url();
  if (await shop.getByText('To accept this order, the shop’s owner must first write where buyers pay.').count()) {
    expect(await shop.getByRole('button', { name: 'Accept the order' }).count() === 0, 'the order can be accepted before the shop says where buyers pay');
    await checkAccessibility(shop, 'a digital order that cannot be accepted yet (en)');
    await shop.getByRole('link', { name: 'Write where buyers pay' }).click();
  } else {
    await shop.goto(`${BASE}/en/seller/${sellerId}/buyers-pay`); // written by a run before this one
  }
  await shop.getByRole('heading', { name: 'Where buyers pay you', level: 1 }).waitFor();
  await shop.getByLabel('telebirr number', { exact: true }).last().fill(NUMBER);
  await shop.getByLabel('The name on it', { exact: false }).fill('Merkato Mobile (DEMO)');
  await shop.getByRole('button', { name: 'Save', exact: true }).click();
  await shop.locator('[data-buyers-pay]').getByText(NUMBER).waitFor();
  await checkAccessibility(shop, 'where buyers pay (en)');
  await fits(shop, 'where buyers pay');
  await shop.goto(orderPage);
  await shop.getByRole('button', { name: 'Accept the order' }).click();
  await shop.getByText('Waiting for the buyer\'s payment. Record it here once the money is in your account.').waitFor();
  await buyer.reload();
  const pay = buyer.locator('[data-digital-pay]');
  await pay.getByText(`Pay Merkato Mobile`, { exact: false }).waitFor();
  await pay.getByText('telebirr number', { exact: true }).waitFor();
  await pay.locator('[data-pay-number]').getByText(NUMBER, { exact: true }).waitFor();
  await pay.getByText('Name: Merkato Mobile (DEMO)', { exact: true }).waitFor();
  // Not on the link that opens without signing in.
  const tracked = await guest.context().request.get(`${BASE}${(await asBuyer('GET', `/api/v1/me/orders/${orderId}?lang=en`)).body.tracking_path}`);
  expect(tracked.ok() && !(await tracked.text()).includes(NUMBER.replaceAll(' ', '').slice(1)), 'the tracking link shows where to pay');
  await buyer.getByText('Your item appears here as soon as the shop records your payment.').waitFor();
  expect(await buyer.locator('[data-digital-download]').count() === 0, 'the photo is offered before the payment is recorded');
  await checkAccessibility(buyer, 'a digital order waiting for payment (en)');
  await fits(buyer, 'a digital order waiting for payment');
  await buyer.screenshot({ path: join(SHOTS, 'digital-pay-shop-en.png'), fullPage: true });
  // "I have paid": the shop reads it at once, and nothing is released by it.
  await pay.getByRole('button', { name: 'I have paid', exact: true }).click();
  await pay.getByLabel('The payment’s reference number', { exact: false }).fill(`demo ${RUN}`);
  await pay.getByRole('button', { name: 'Tell the shop', exact: true }).click();
  await pay.getByText(`reference DEMO${RUN}`, { exact: false }).waitFor();
  expect(await buyer.locator('[data-digital-download]').count() === 0, '"I have paid" released the photo');
  await shop.reload();
  await shop.locator('[data-buyer-said-paid]').getByText(`reference DEMO${RUN}`, { exact: false }).waitFor();
  await checkAccessibility(shop, 'the buyer says they have paid (en)');
  await fits(shop, 'the buyer says they have paid');
  console.log('5 the shop said where buyers pay and accepted; the buyer is told where, says "I have paid", and the shop reads it');

  // 6. The shop records the payment, which releases the photo at once.
  await shop.getByRole('button', { name: 'Record the payment and release the item' }).click();
  const release = shop.locator('form', { has: shop.locator('select[name=method]') });
  await release.getByText('Record the payment only once the money is in your account', { exact: false }).waitFor();
  expect(await release.locator('select[name=method] option[value=cash]').count() === 0, 'cash can be recorded for a digital item');
  await checkAccessibility(shop, 'recording a digital payment (en)');
  await fits(shop, 'recording a digital payment');
  await shop.screenshot({ path: join(SHOTS, 'digital-release-en.png'), fullPage: true });
  const record = release.getByRole('button', { name: 'Record the payment and release the item' });
  await green(record, 'the button that records the payment');
  await record.click();
  await release.waitFor({ state: 'detached' });
  await shop.getByText('Released to the buyer.').waitFor();
  const released = (await asShop('GET', `/api/v1/seller/${sellerId}/orders/${part.id}`)).body;
  expect(released.status === 'delivered' && released.paid_method === 'telebirr' && released.paid_at, `the shop's order after the payment: ${released.status} ${released.paid_method}`);
  console.log('6 the shop recorded the telebirr payment: the photo is released');

  // 7. The buyer downloads it: exactly the bytes the shop sold.
  await buyer.reload();
  await buyer.getByText('entoto-sunrise.png').waitFor();
  await green(buyer.locator('[data-digital-download]'), 'the Download button');
  const [download] = await Promise.all([buyer.waitForEvent('download'), buyer.locator('[data-digital-download]').click()]);
  expect(download.suggestedFilename() === 'entoto-sunrise.png', `the download's name: ${download.suggestedFilename()}`);
  const got = readFileSync(await download.path());
  expect(got.equals(PHOTO), `the downloaded file differs: ${got.length} bytes, sold ${PHOTO.length}`);
  await checkAccessibility(buyer, 'a released digital order (en)');
  await fits(buyer, 'a released digital order');
  await buyer.screenshot({ path: join(SHOTS, 'digital-download-en.png'), fullPage: true });
  console.log(`7 the buyer downloaded ${download.suggestedFilename()}: the same ${got.length} bytes`);

  // 8. The link works only for its buyer: not for a visitor, not for the shop.
  const link = download.url();
  for (const [who, context] of [['a visitor', guestContext], ['the shop', shop.context()]]) {
    const answer = await context.request.get(link, { maxRedirects: 0 });
    expect([401, 403].includes(answer.status()), `${who} opened the buyer's download link: ${answer.status()}`);
  }
  // The buyer's own link with one character of its signature changed.
  const forgedLink = link.replace(/signature=([^&]+)/, (_, signature) => `signature=${signature.slice(0, -1)}${signature.endsWith('0') ? '1' : '0'}`);
  expect(forgedLink !== link, `no signature in the link: ${link}`);
  const forged = await buyer.context().request.get(forgedLink, { maxRedirects: 0 });
  expect(forged.status() === 403, `a forged link answered ${forged.status()}`);
  console.log('8 the download link refuses a visitor, the shop and a forged signature');

  // 9. The same pages in Amharic.
  for (const path of [`/am/orders/${orderId}`, `/am/p/${listing.slug}`, '/am/cart']) {
    await buyer.goto(`${BASE}${path}`);
    await checkAccessibility(buyer, path);
    await fits(buyer, path);
  }
  for (const path of [`/am/seller/${sellerId}/orders/${part.id}`, `/am/seller/${sellerId}/listings/${productId}`, `/am/seller/${sellerId}/offers`]) {
    await shop.goto(`${BASE}${path}`);
    await checkAccessibility(shop, path);
    await fits(shop, path);
  }
  await shop.goto(`${BASE}/am/seller/${sellerId}/listings/new`);
  await shop.getByLabel('ዲጂታል ዕቃ', { exact: true }).check();
  await checkAccessibility(shop, 'a new digital listing (am)');
  await fits(shop, 'a new digital listing (am)');
  await guest.goto(`${BASE}/am/checkout/guest`);
  await checkAccessibility(guest, 'a guest with a digital item (am)');
  await buyer.goto(`${BASE}/am/orders/${orderId}`);
  await buyer.screenshot({ path: join(SHOTS, 'digital-download-am.png'), fullPage: true });
  console.log('9 the same pages in Amharic');

  expect(errors.length === 0, `console errors: ${errors.join(' | ')}`);
} finally {
  await browser.close();
}
