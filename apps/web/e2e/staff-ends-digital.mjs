// What MarkX staff do about a digital order that was said to be paid (D-135), on a
// 360-pixel phone and a desktop screen, in a real browser against a running API
// (8000) and web app (3000) filled by scripts/seed_demo.py (DEMO data; the fake
// SMS sender). The numbers, references and the reason are made up:
//
//   MARKX_DEMO_TOTP_SECRET=… node e2e/staff-ends-digital.mjs [screenshot-folder]
//
// 1. The buyer paid, the shop says it received nothing, and the buyer asks MarkX
//    for help. Staff mark the report as looked at: the buyer reads it.
// 2. Staff write to both sides in the order, and both answer there.
// 3. Staff end the order with a reason: both read it and answer; no payment is
//    recorded and the key is shown to nobody.
//
// English and Amharic, axe on every new part of a page.
import { spawnSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

import { BASE, caller, expect, inBothLanguages, main, nothingElseWentWrong, PHONE, SHOPS, signIn, signInStaff, watch } from './phone.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const TOTP = process.env.MARKX_DEMO_TOTP_SECRET;
expect(TOTP, 'set MARKX_DEMO_TOTP_SECRET to the demo staff secret the seed printed');
const RUN = `${randomInt(1e5, 1e6)}`;
const words = Object.fromEntries(['en', 'am'].map((lang) => [lang, JSON.parse(readFileSync(new URL(`../messages/${lang}.json`, import.meta.url), 'utf8'))]));
const { admin: a, received: r } = words.en;
const COVER = 'iVBORw0KGgoAAAANSUhEUgAAAHgAAABaCAIAAAD8YgW4AAAA4UlEQVR4nO3QQRHAIADAMEDIdCIRWVOx8liioNf57DP43rod8BdGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjL6p6AhINcwbMAAAAAElFTkSuQmCC';
const button = (part, name) => part.getByRole('button', { name, exact: true });

const browser = await chromium.launch();
try {
  const signedIn = async (who, phone) => {
    const page = await (await browser.newContext({ ...PHONE, ...(shots ? { deviceScaleFactor: 2 } : {}) })).newPage();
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

  // 0. A licence key, accepted, said to be paid, not received, and a call for help.
  const shop = await signedIn('the shop', SHOPS['bole-phone-house']);
  const asShop = caller(shop);
  const sellerId = (await asShop('GET', '/api/v1/me')).body.sellers.find((one) => one.store_slug === 'bole-phone-house').seller_id;
  await done(asShop('PUT', `/api/v1/seller/${sellerId}/buyer-payment-account`, { kind: 'telebirr', account_name: 'Bole Phone House (DEMO)', account_number: '0911 000 998' }), 'where buyers pay');
  const listing = await shop.evaluate(async ([id, run, cover]) => {
    const csrf = decodeURIComponent((document.cookie.split('; ').find((c) => c.startsWith('markx_csrf=')) || '=').split('=')[1]);
    const categories = await (await fetch('/api/v1/catalog/categories?lang=en')).json();
    const all = (list) => list.flatMap((one) => [one, ...all(one.children ?? [])]);
    const form = new FormData();
    form.append('listing', JSON.stringify({
      category_id: all(categories).at(-1).id, title_en: `Exam key ${run} (DEMO)`, description_en: 'A made-up licence key for the demo.', condition: 'new', handmade: false,
      price_santim: 20000, quantity: 0, digital_delivery: 'key', delivers_by_seller_rider: false, offers_shop_collection: false, accepts_banned_list: true,
    }));
    form.append('photos', new Blob([Uint8Array.from(atob(cover), (c) => c.charCodeAt(0))], { type: 'image/png' }), 'cover.png');
    const answer = await fetch(`/api/v1/seller/${id}/listings?lang=en`, { method: 'POST', body: form, headers: { 'X-MarkX-Client': 'web', 'X-CSRF-Token': csrf } });
    return { status: answer.status, body: await answer.json() };
  }, [sellerId, RUN, COVER]);
  expect(listing.status === 201, `the listing: ${listing.status} ${JSON.stringify(listing.body)}`);
  const worker = spawnSync('uv', ['run', 'python', '-m', 'markx.worker', '--once'], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(worker.status === 0, `the worker pass failed: ${worker.stderr.slice(-400)}`);
  const buyer = await signedIn('the buyer', `0916${String(randomInt(0, 1e6)).padStart(6, '0')}`);
  const asBuyer = caller(buyer);
  await done(asBuyer('PUT', `/api/v1/cart/items/${listing.body.offer_id}`, { quantity: 1 }), 'the cart');
  const quote = await done(asBuyer('POST', '/api/v1/checkout/quote?lang=en', { deliveries: [] }), 'the quote');
  const order = await done(asBuyer('POST', '/api/v1/checkout', { deliveries: [], payment_method: 'telebirr', expected_total_santim: quote.grand_total_santim, idempotency_key: `journey-ends-digital-${RUN}` }), 'the order');
  const partId = order.seller_orders[0].id;
  const [mine, theirs] = [`/orders/${order.id}`, `/seller/${sellerId}/orders/${partId}`];
  const part = `/api/v1/me/orders/${order.id}/seller-orders/${partId}`;
  await done(asShop('POST', `/api/v1${theirs}/confirm`, {}), 'accepting it');
  await done(asBuyer('POST', `${part}/paid`, { method: 'telebirr', reference: `DEMO${RUN}` }), 'I have paid');
  const claim = (await done(asShop('GET', `/api/v1${theirs}`), 'the order')).digital_payment.claims.at(-1).id;
  await done(asShop('POST', `/api/v1${theirs}/payment-not-received`, { claim_id: claim }), 'not received');
  await done(asBuyer('POST', `${part}/payment-problem`, { description: 'Demo: I paid and got no key.' }), 'asking for help');

  // 1. Looked at.
  const staff = await (await browser.newContext({ viewport: { width: 1280, height: 900 }, ...(shots ? { deviceScaleFactor: 2 } : {}) })).newPage();
  watch(staff, 'staff');
  const refusals = await signInStaff(staff, TOTP);
  const desk = `/admin/orders?code=${order.code}`;
  const sees = (page) => page.locator('[data-staff-received]');
  await inBothLanguages(staff, desk, sees, 'a reported digital order, for staff', { shots, name: 'digital-staff' });
  await staff.goto(`${BASE}/en${desk}`, { waitUntil: 'networkidle' });
  await button(sees(staff), a.reportLook).click();
  await sees(staff).getByText('Looked at on', { exact: false }).waitFor();
  await inBothLanguages(staff, '/admin/problems', (page) => page.locator('li', { hasText: order.code }).getByText(/Looked at on|የታየው/), 'the list, looked at', { shots, name: 'digital-staff-list' });
  await inBothLanguages(buyer, mine, (page) => main(page).getByText(/MarkX staff looked at it on|የማርክኤክስ ሰራተኞች በ.+ ተመልክተውታል/), 'the buyer reads that it was looked at', { shots, name: 'digital-looked-at' });
  console.log('1 staff looked at the report, and the buyer reads it');

  // 2. Written to both.
  const talk = (page) => main(page).locator('[data-buyer-talk]');
  const shopTalk = (page) => main(page).locator('[data-shop-talk]');
  expect(await buyer.locator('main form textarea[name=body]').count() === 0, 'the buyer can write before staff have asked');
  await staff.goto(`${BASE}/en${desk}`, { waitUntil: 'networkidle' });
  await sees(staff).locator('textarea[name=body]').fill('Demo: please send us the last four digits of the number you paid to.');
  await button(sees(staff), a.askBothSend).click();
  await sees(staff).getByText('Demo: please send us the last four digits', { exact: false }).waitFor();
  for (const [page, path, box, answer] of [[buyer, mine, talk, 'Demo: 0998.'], [shop, theirs, shopTalk, 'Demo: that is ours, and nothing came.']]) {
    await page.goto(`${BASE}/en${path}`, { waitUntil: 'networkidle' });
    await box(page).getByLabel(r.talkLabel).fill(answer);
    await button(box(page), r.talkSend).tap();
    await main(page).getByText(r.talkSent).waitFor();
  }
  await inBothLanguages(buyer, mine, talk, 'the messages, for the buyer', { shots, name: 'digital-talk' });
  console.log('2 staff wrote to both, and both answered in the order');

  // 3. Ended with a reason.
  await staff.goto(`${BASE}/en${desk}`, { waitUntil: 'networkidle' });
  await sees(staff).locator('textarea[name=reason]').fill('Demo: no payment can be found, so MarkX ends this order.');
  await button(sees(staff), a.reportEnd).click();
  await staff.locator('[data-staff-received] textarea[name=reason]').waitFor({ state: 'detached' });
  for (const [page, path, name, line] of [[buyer, mine, 'digital-ended-buyer', 'staffEndedBuyer'], [shop, theirs, 'digital-ended-shop', 'staffEndedShop']]) {
    await inBothLanguages(page, path, (one, lang) => main(one).locator('[data-ended-by-staff]').getByText(words[lang].digitalPay[line]), `ended by staff (${name})`, { shots, name });
    await main(page).getByText('Demo: no payment can be found', { exact: false }).waitFor();
  }
  await talk(buyer).getByLabel(r.talkLabel).fill('Demo: I will ask my telebirr shop.');
  await button(talk(buyer), r.talkSend).tap();
  await main(buyer).getByText(r.talkSent).waitFor();
  const after = await done(asBuyer('GET', `/api/v1/me/orders/${order.id}?lang=en`), 'the order');
  const ended = after.seller_orders[0];
  expect(ended.status === 'cancelled' && ended.paid_at === null && ended.items[0].digital_released_at === null, `after staff ended it: ${JSON.stringify(ended)}`);
  // On the page itself: the number is the rule's own (D-145).
  await main(buyer).locator('[data-ended-by-staff]').getByText('you can answer there for 7 days').waitFor();
  console.log('3 staff ended the order with a reason; both read it and can answer; nothing was released or recorded');

  // 4. Eight days later nobody is told any more that it can be answered (D-137).
  const later = spawnSync('uv', ['run', 'python', '-c', `import sys, uuid
from datetime import UTC, datetime, timedelta
from sqlalchemy import update
from markx import registry
from markx.core.db import session_scope
from markx.orders.models import DigitalPayment
with session_scope() as db:
    db.execute(update(DigitalPayment).where(DigitalPayment.seller_order_id == uuid.UUID(sys.argv[1])).values(ended_by_staff_at=datetime.now(UTC) - timedelta(days=8)))`, ended.id], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(later.status === 0, later.stderr.slice(-600));
  for (const [page, path, name] of [[buyer, mine, 'digital-ended-later-buyer'], [shop, theirs, 'digital-ended-later-shop']]) {
    await inBothLanguages(page, path, (one, lang) => main(one).locator('[data-ended-by-staff]').getByText(words[lang].digitalPay.staffEndedOver, { exact: true }), `eight days later (${name})`, { shots, name });
    expect(await main(page).locator('textarea[name=body]').count() === 0, `${name}: it can still be answered`);
  }
  console.log('4 eight days later the page no longer says that the reason can be answered');

  nothingElseWentWrong(Array.from({ length: refusals }, () => ['staff', 401]));
  console.log('STAFF AND A DIGITAL ORDER: ALL PASSED');
} finally {
  await browser.close();
}
