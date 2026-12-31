// The buyer of a digital item is not left alone (D-132), on a 360-pixel phone
// with a touch screen, in a real browser against a running API (8000) and web
// app (3000) filled by scripts/seed_demo.py (DEMO data; the fake SMS sender):
//
//   MARKX_DEMO_TOTP_SECRET=... node e2e/digital-paying.mjs [screenshot-folder]
//
// 1. A demo shop has accepted the order of a licence key. The buyer says "I
//    have paid", once more after a lost connection; the page says what the shop does now, from when MarkX helps,
//    and, before cancelling, that MarkX does not hold the money.
// 2. The shop answers "I have not received it". The buyer reads that, and
//    corrects the reference; the shop reads the new one.
// 3. The buyer reports a problem. MarkX staff see the order in their list and
//    everything that was said on its page. Nothing was released so far.
// 4. The shop records the payment after all: the buyer has the key, and the
//    order is gone from the staff's list.
//
// English and Amharic. Each run lists one key and makes one new buyer.
import { spawnSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { createRequire } from 'node:module';

import { accessible, BASE, caller, connection, expect, main, nothingElseWentWrong, PHONE, SHOPS, signIn, watch } from './phone.mjs';
import { unusedCode } from './staff-code.mjs';
import { BRAND, messages } from './name.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const TOTP = process.env.MARKX_DEMO_TOTP_SECRET;
expect(TOTP, 'set MARKX_DEMO_TOTP_SECRET to the demo staff secret the seed printed');
const RUN = `${randomInt(1e5, 1e6)}`;
// Made up, and saying so: nobody pays anything to this number, and the key opens nothing.
const NUMBER = '0911 000 998';
const KEY = `TEST-ONLY-${RUN}-ABCD`;
const words = Object.fromEntries(['en', 'am'].map((lang) => [lang, messages(lang)]));
const COVER = 'iVBORw0KGgoAAAANSUhEUgAAAHgAAABaCAIAAAD8YgW4AAAA4UlEQVR4nO3QQRHAIADAMEDIdCIRWVOx8liioNf57DP43rod8BdGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjL6p6AhINcwbMAAAAAElFTkSuQmCC';
const button = (part, name) => part.getByRole('button', { name, exact: true });
const shot = (page, name) => (shots ? page.screenshot({ path: `${shots}/digital-paying-${name}.png`, fullPage: true }) : null);

const browser = await chromium.launch();
try {
  const signedIn = async (who, phone) => {
    const page = await (await browser.newContext(PHONE)).newPage();
    watch(page, who);
    await page.goto(`${BASE}/en/sign-in?next=/en/cart`);
    await signIn(page, phone);
    await page.waitForURL(`${BASE}/en/cart`);
    return page;
  };
  const done = async (answer, what) => {
    const { status, body } = await answer;
    expect(status >= 200 && status < 300, `${what}: ${status} ${JSON.stringify(body)}`);
    return body;
  };
  /** The page as it is now, in one language: read again, checked, kept. */
  const read = async (page, path, lang, label, name) => {
    await page.goto(`${BASE}/${lang}${path}`, { waitUntil: 'networkidle' });
    await accessible(page, `${label} (${lang})`);
    await shot(page, `${name}-${lang}`);
  };

  // 0. A shop that says where buyers pay sells a licence key.
  const shop = await signedIn('the shop', SHOPS['bole-phone-house']);
  const asShop = caller(shop);
  const sellerId = (await asShop('GET', '/api/v1/me')).body.sellers.find((one) => one.store_slug === 'bole-phone-house').seller_id;
  await done(asShop('PUT', `/api/v1/seller/${sellerId}/buyer-payment-account`, { kind: 'telebirr', account_name: 'Bole Phone House (DEMO)', account_number: NUMBER }), 'where buyers pay');
  const listing = await shop.evaluate(async ([id, run, cover]) => {
    const csrf = decodeURIComponent((document.cookie.split('; ').find((c) => c.startsWith('markx_csrf=')) || '=').split('=')[1]);
    const categories = await (await fetch('/api/v1/catalog/categories?lang=en')).json();
    const all = (list) => list.flatMap((one) => [one, ...all(one.children ?? [])]);
    const form = new FormData();
    form.append('listing', JSON.stringify({
      category_id: all(categories).at(-1).id, title_en: `Course code ${run} (DEMO)`, description_en: 'A made-up licence key for the demo.', condition: 'new', handmade: false,
      price_santim: 15000, quantity: 0, digital_delivery: 'key', delivers_by_seller_rider: false, offers_shop_collection: false, accepts_banned_list: true,
    }));
    form.append('photos', new Blob([Uint8Array.from(atob(cover), (c) => c.charCodeAt(0))], { type: 'image/png' }), 'cover.png');
    const answer = await fetch(`/api/v1/seller/${id}/listings?lang=en`, { method: 'POST', body: form, headers: { 'X-MarkX-Client': 'web', 'X-CSRF-Token': csrf } });
    return { status: answer.status, body: await answer.json() };
  }, [sellerId, RUN, COVER]);
  expect(listing.status === 201, `the listing: ${listing.status} ${JSON.stringify(listing.body)}`);
  const worker = spawnSync('uv', ['run', 'python', '-m', 'markx.worker', '--once'], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(worker.status === 0, `the worker pass failed: ${worker.stderr.slice(-400)}`);

  // The order, placed by the API as the checkout page does, and accepted.
  const buyer = await signedIn('the buyer', `0916${String(randomInt(0, 1_000_000)).padStart(6, '0')}`);
  const asBuyer = caller(buyer);
  await done(asBuyer('PUT', `/api/v1/cart/items/${listing.body.offer_id}`, { quantity: 1 }), 'the cart');
  const quote = await done(asBuyer('POST', '/api/v1/checkout/quote?lang=en', { deliveries: [] }), 'the quote');
  const order = await done(asBuyer('POST', '/api/v1/checkout', { deliveries: [], payment_method: 'telebirr', expected_total_santim: quote.grand_total_santim, idempotency_key: `journey-digital-paying-${RUN}` }), 'the order');
  const partId = order.seller_orders[0].id;
  await done(asShop('POST', `/api/v1/seller/${sellerId}/orders/${partId}/confirm`, {}), 'accepting it');
  const mine = `/orders/${order.id}`;
  const theirs = `/seller/${sellerId}/orders/${partId}`;
  const pay = main(buyer).locator('[data-digital-pay]');
  const say = async (reference, opens) => {
    await button(pay, opens).tap();
    await pay.getByLabel('The payment’s reference number', { exact: false }).fill(reference);
    await button(pay, 'Tell the shop').tap();
  };

  // 1. "I have paid".
  await read(buyer, mine, 'am', 'where to pay', 'pay');
  await read(buyer, mine, 'en', 'where to pay', 'pay');
  await say('ok', 'I have paid');
  await pay.getByText(words.en.apiErrors.payment_reference_invalid).waitFor();
  await pay.getByLabel('The payment’s reference number', { exact: false }).fill(`demo ${RUN}`);
  // The connection is lost, and "Try again" sends the same form.
  connection.drop();
  await buyer.route('**/paid', (route) => route.abort('connectionfailed'));
  await button(pay, 'Tell the shop').tap();
  await pay.locator('[data-retry]').waitFor();
  await buyer.unroute('**/paid');
  connection.back();
  await pay.locator('[data-retry]').tap();
  await pay.getByText(`reference DEMO${RUN}.`, { exact: false }).waitFor();
  await pay.getByText('This order is not cancelled by itself now.', { exact: false }).waitFor();
  await pay.getByText(new RegExp(String.raw`If the shop does not answer by .+, you can ask ${BRAND} for help here\.`)).waitFor();
  expect(await button(pay, 'Report a problem').count() === 0, 'a problem can be reported before the shop had its time');
  await button(main(buyer), 'Cancel this part').tap();
  await main(buyer).getByText('You said you have paid Bole Phone House', { exact: false }).waitFor();
  await button(main(buyer), 'Keep my order').tap();
  await read(buyer, mine, 'am', 'said to be paid', 'said');
  await read(buyer, mine, 'en', 'said to be paid', 'said');
  console.log(`1 "I have paid": what the shop does now, from when ${BRAND} helps, and a warning before cancelling`);

  // 2. "I have not received it", and the correction.
  await read(shop, theirs, 'am', 'the buyer says they paid', 'shop');
  await read(shop, theirs, 'en', 'the buyer says they paid', 'shop');
  await main(shop).locator('[data-buyer-said-paid]').getByText(`reference DEMO${RUN}`, { exact: false }).waitFor();
  await button(main(shop), 'I have not received it').tap();
  await main(shop).getByText('The buyer is told at once, and can correct the reference', { exact: false }).waitFor();
  await button(main(shop), 'I have not received it').tap();
  await main(shop).getByText(/You answered on .+ that you had not received it\./).waitFor();
  await read(buyer, mine, 'am', 'the shop received nothing', 'not-received');
  await read(buyer, mine, 'en', 'the shop received nothing', 'not-received');
  await pay.getByText('The shop says it has not received this payment', { exact: false }).waitFor();
  await pay.getByText(new RegExp(String.raw`If you do nothing, the shop can end this order from .+\. If you have paid, correct the reference or ask ${BRAND} for help before then\.`)).waitFor();
  await say(`right${RUN}`, 'Correct the reference');
  await pay.getByText(`reference RIGHT${RUN}.`, { exact: false }).waitFor();
  await shop.reload();
  await main(shop).locator('[data-buyer-said-paid]').getByText(`reference RIGHT${RUN}`, { exact: false }).waitFor();
  console.log('2 the shop answers "I have not received it"; the buyer reads it and corrects the reference; the shop reads the new one');

  // 3. MarkX is asked for help.
  await button(pay, 'Report a problem').tap();
  await pay.getByText(`${BRAND} never holds your money`, { exact: false }).waitFor();
  await pay.getByLabel('Tell us what happened').fill('Demo: I paid and got no key.');
  await button(pay, 'Send report').tap();
  await pay.getByText(new RegExp(String.raw`You reported this to ${BRAND} on `)).waitFor();
  await read(buyer, mine, 'am', `reported to ${BRAND}`, 'reported');
  await read(buyer, mine, 'en', `reported to ${BRAND}`, 'reported');
  expect(!(await main(buyer).innerText()).includes(KEY), 'the key is shown before the payment was recorded');
  const staff = await (await browser.newContext({ viewport: { width: 1280, height: 900 } })).newPage();
  watch(staff, 'staff');
  await staff.goto(`${BASE}/en/admin/sign-in`);
  await staff.fill('input[name=phone]', '0911000900');
  await staff.fill('input[name=password]', process.env.MARKX_DEMO_STAFF_PASSWORD || 'demo-only-staff-password-1');
  let refusals = 0;
  // A code already taken in this half minute is refused once (replay protection).
  for (;;) {
    await staff.fill('input[name=totp]', await unusedCode(TOTP));
    await staff.getByRole('button', { name: 'Sign in', exact: true }).click();
    if ((await Promise.race([staff.waitForURL(/\/en\/admin(?!\/sign-in)/).then(() => 'in'), staff.locator('form [role=alert]').waitFor().then(() => 'refused')])) === 'in') break;
    refusals += 1;
    expect(refusals < 3, 'the administrator cannot sign in');
    await staff.waitForTimeout(30_000 - (Date.now() % 30_000) + 1_000);
  }
  for (const lang of ['am', 'en']) {
    await read(staff, '/admin/problems', lang, 'the list of problems with a digital order', 'staff-list');
    const row = staff.locator('li', { hasText: order.code });
    await row.getByText(words[lang].problemType.paid_not_released).waitFor();
    await read(staff, `/admin/orders?code=${order.code}`, lang, 'a digital order with a problem, for staff', 'staff-order');
    const told = await staff.locator('[data-staff-paid]').innerText();
    expect(told.includes(`DEMO${RUN}`) && told.includes(`RIGHT${RUN}`) && told.includes('Demo: I paid and got no key.') && told.includes('0998') && !told.includes('911000998'), `what staff read (${lang}): ${told}`);
  }
  console.log(`3 the buyer asked ${BRAND} for help; staff see the order in their list and everything that was said; nothing was released`);

  // 4. The money is there after all.
  await shop.reload({ waitUntil: 'networkidle' });
  await main(shop).getByText(new RegExp(String.raw`The buyer asked ${BRAND} for help on `)).waitFor();
  await button(main(shop), 'Record the payment and release the item').tap();
  const release = main(shop).locator('form', { has: shop.locator('select[name=method]') });
  await release.getByLabel('Licence key for', { exact: false }).fill(KEY);
  await button(release, 'Record the payment and release the item').tap();
  await main(shop).getByText('Released to the buyer.').waitFor();
  await buyer.reload({ waitUntil: 'networkidle' });
  await main(buyer).locator('[data-digital-key]').getByText(KEY).waitFor();
  expect(await pay.count() === 0, 'the released order still asks for a payment');
  await staff.goto(`${BASE}/en/admin/problems`, { waitUntil: 'networkidle' });
  expect(await staff.locator('li', { hasText: order.code }).count() === 0, 'the released order is still in the list of problems');
  console.log('4 the shop recorded the payment: the buyer has the key, and the order left the list of problems');
  nothingElseWentWrong(Array.from({ length: refusals }, () => ['staff', 401]));
  console.log('paying for a digital item: all steps passed');
} finally {
  await browser.close();
}
