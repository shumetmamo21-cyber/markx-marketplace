// Nobody gets stuck at the door, or at the second order (D-183), on a 360-pixel phone with a touch
// screen, in a real browser against a running API (8000) and web app (3000) filled by
// scripts/seed_demo.py (DEMO data):
//
//   MARKX_DEMO_TOTP_SECRET=... node e2e/lost-phone.mjs [screenshot-folder]
//
// 1. Somebody who signs in with Telegram alone reads on an open order that an email address with a
//    password opens it on any phone, and puts it away for good.
// 2. The phone is lost while the rider is at the door. Where the code is typed, the shop and the rider
//    read what to do, with MarkX's contact where it is published. Staff call the buyer: a wrong password
//    changes nothing; then the order counts as handed over, and both sides read why.
// 3. Somebody with an email address orders for the first time, and again: the page says which order is
//    still open, what ends the limit, and leads there. Handed over, the second one goes. A guest reads the
//    same of an order without an account.
//
// Everything in English and in Amharic, with the accessibility check.
import { spawnSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

import { accessible, BASE, caller, expect, fits, main, nothingElseWentWrong, PHONE, SHOPS, signIn, signInStaff, watch, weigh, weightOf } from './phone.mjs';
import { choosePlace } from './place.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const TOTP = process.env.MARKX_DEMO_TOTP_SECRET;
expect(TOTP, 'set MARKX_DEMO_TOTP_SECRET to the demo staff secret the seed printed');
const LANGS = ['am', 'en'];
const WORDS = Object.fromEntries(LANGS.map((lang) => [lang, JSON.parse(readFileSync(new URL(`../messages/${lang}.json`, import.meta.url), 'utf8'))]));
const { en } = WORDS;
const RUN = `${randomInt(1e7, 1e8)}`;
const CONTACT = 'Telegram @markx_demo_help';
const SHOP = 'bole-phone-house';
const put = (words, values) => words.replace(/\{(\w+)\}/g, (_, name) => values[name] ?? '');
const button = (part, name) => part.getByRole('button', { name, exact: true });
const plain = async (part) => (await part.innerText()).replace(/\s+/g, ' ');

const shot = async (page, name, lang) => {
  if (!shots) return;
  await page.addStyleTag({ content: '.bottom-bar, .buy-bar { position: static !important; }' });
  for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
    await page.setViewportSize(size);
    await page.waitForTimeout(200);
    await page.screenshot({ path: `${shots}/lost-phone-${name}-${device}-${lang}.png`, fullPage: true });
  }
};
const at = (page, lang, path) => page.goto(`${BASE}/${lang}${path}`, { waitUntil: 'networkidle' });
const inBoth = async (page, path, name, says, before) => {
  for (const lang of LANGS) {
    await at(page, lang, path);
    if (before) await before(page, WORDS[lang]);
    const words = await plain(main(page));
    for (const part of says(WORDS[lang], lang)) expect(words.includes(part.replace(/\s+/g, ' ')), `${name} (${lang}) does not say "${part}": ${words.slice(0, 2500)}`);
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
const inPython = (code, ...args) => {
  const run = spawnSync('uv', ['run', 'python', '-c', code, ...args], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(run.status === 0, `the preparation: ${run.stderr.slice(-600)}`);
};
const contact = (value) => inPython(`import sys
from markx.core import settings_store
from markx.core.db import session_scope
with session_scope() as db:
    settings_store.set_setting(db, 'support.contact', sys.argv[1])`, value);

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
  await done(asShop('PUT', `/api/v1/seller/${id}/hours`, { week: Array(7).fill({ open: '00:00', close: '24:00' }) }), 'the hours');
  const offers = (await done(asShop('GET', `/api/v1/seller/${id}/offers?lang=en`), 'the offers')).filter((one) => one.status === 'active' && one.delivers_by_seller_rider && one.available > 0 && one.price_santim < 4_000_000);
  expect(offers.length > 0, 'the demo shop has nothing to send');
  const [offer] = offers;
  // Enough of it for every order below, also on a run after this one.
  await done(asShop('PUT', `/api/v1/seller/${id}/offers/${offer.id}/stock`, { on_hand: 20 }), 'the stock');
  const area = (await done(asShop('GET', '/api/v1/delivery/zones'), 'the areas')).flatMap((zone) => zone.areas ?? [])[0];
  /** An order by the page's own session. */
  const orders = async (page) => {
    const call = caller(page);
    const address = await done(call('POST', '/api/v1/me/addresses', { recipient_name: 'Selam Demo', phone: `0911${RUN.slice(0, 6)}`, delivery_area_id: area.id, landmark: 'Demo building, second floor' }), 'the address');
    await done(call('PUT', `/api/v1/cart/items/${offer.id}`, { quantity: 1 }), 'the cart');
    const deliveries = [{ store_slug: SHOP, method: 'seller_rider' }];
    const quote = await done(call('POST', '/api/v1/checkout/quote?lang=en', { address_id: address.id, deliveries }), 'the quote');
    return done(call('POST', '/api/v1/checkout?lang=en', { address_id: address.id, deliveries, payment_method: 'cash', expected_total_santim: quote.grand_total_santim, idempotency_key: `lost-${RUN}-${randomInt(1e6)}` }), 'the order');
  };
  const steps = async (part, ...names) => {
    for (const name of names) await done(asShop('POST', `/api/v1/seller/${id}/orders/${part}/${name}`, name === 'dispatch' ? { rider_name: 'Demo rider', rider_phone: '0911000777' } : {}), name);
  };

  // 1. Telegram alone.
  const phone = `0916${RUN.slice(0, 6)}`;
  const buyer = await open('the buyer', phone);
  const mine = await orders(buyer);
  inPython(`import sys
from datetime import UTC, datetime
from sqlalchemy import update
from markx.accounts.models import User
from markx.core.db import session_scope
with session_scope() as db:
    db.execute(update(User).where(User.phone == '+251' + sys.argv[1][1:]).values(telegram_id=int(sys.argv[2]), bound_telegram_id=int(sys.argv[2]), telegram_linked_at=datetime.now(UTC)))`, phone, RUN);
  const part = mine.seller_orders[0].id;
  await steps(part, 'confirm', 'ready', 'dispatch');
  await inBoth(buyer, `/orders/${mine.id}`, 'any-phone', (t) => [t.orders.anyPhoneTitle, t.orders.anyPhone, t.orders.handoverTitle]);
  const hint = main(buyer).locator('[data-any-phone]');
  expect((await hint.getByRole('link', { name: en.orders.anyPhoneGo }).getAttribute('href')).startsWith('/en/account?show=security'), 'the way to an email address leads elsewhere');
  await button(hint, en.orders.anyPhoneNo).tap();
  await hint.waitFor({ state: 'detached' });
  await buyer.reload({ waitUntil: 'networkidle' });
  expect(await hint.count() === 0, 'what was put away comes back');
  console.log('1 whoever has only Telegram reads how to open an order on any phone, and puts it away for good');

  // 2. The phone is lost.
  const url = (await done(asShop('POST', `/api/v1/seller/${id}/orders/${part}/rider-link`, {}), "the rider's link")).url;
  const road = await open('the rider');
  const typing = async (page, t) => { await button(main(page), t.seller.handover).first().tap(); await main(page).locator('input[name=code]').waitFor(); };
  await inBoth(shop, `/seller/${id}/orders/${part}`, 'shop-no-contact', (t) => [t.seller.noCodeHelp], typing);
  contact(CONTACT);
  await inBoth(shop, `/seller/${id}/orders/${part}`, 'shop', (t) => [put(t.seller.noCode, { contact: CONTACT })], typing);
  for (const lang of LANGS) {
    await road.goto(`${BASE}/${lang}/rider${new URL(url).hash}`, { waitUntil: 'networkidle' });
    await road.locator('[data-rider=open]').waitFor();
    expect((await plain(main(road))).includes(put(WORDS[lang].rider.noCode, { contact: CONTACT })), `the rider does not read what to do (${lang})`);
    await accessible(road, `the rider's page (${lang})`);
    await shot(road, 'rider', lang);
  }
  const staff = await (await browser.newContext(PHONE)).newPage();
  watch(staff, 'staff');
  await signInStaff(staff, TOTP);
  const unfold = async (page, t) => { await main(page).locator('[data-by-phone=open] summary').tap(); await main(page).locator('[data-by-phone] input[name=reached]').waitFor(); };
  await inBoth(staff, `/admin/orders?code=${mine.code}`, 'staff', (t) => [t.admin.phoneTitle, t.admin.phoneLead, t.admin.phoneWhat, 'Selam Demo', `+251911${RUN.slice(0, 6)}`, 'Demo building, second floor'], unfold);
  const form = main(staff).locator('[data-by-phone] form');
  await form.locator('input[name=reached]').fill('Selam Demo');
  await form.locator('input[name=reached_at]').fill('0911 12 34 56');
  await form.locator('input[name=password]').fill('not my password');
  await button(form, en.admin.phoneDo).tap();
  await main(staff).getByText(en.apiErrors.staff_password_wrong).waitFor();
  expect((await done(caller(buyer)('GET', `/api/v1/me/orders/${mine.id}`), 'the order')).seller_orders[0].status === 'out_for_delivery', 'a wrong password changed the order');
  await form.locator('input[name=password]').fill(process.env.MARKX_DEMO_STAFF_PASSWORD || 'demo-only-staff-password-1');
  await staff.waitForTimeout(1_100);
  await button(form, en.admin.phoneDo).tap();
  await main(staff).locator('[data-by-phone=done]').waitFor();
  await inBoth(staff, `/admin/orders?code=${mine.code}`, 'staff-done', () => ['Selam Demo', '0911 12 34 56']);
  await inBoth(buyer, `/orders/${mine.id}`, 'buyer-done', (t) => [t.orders.problem], async (page, t) => {
    await main(page).locator('details', { hasText: t.orders.timeline }).locator('summary').first().tap();
    await main(page).getByText(t.orders.reason_confirmed_by_phone).first().waitFor();
  });
  await inBoth(shop, `/seller/${id}/orders/${part}`, 'shop-done', (t) => [t.seller.recordPayment]);
  await done(asShop('POST', `/api/v1/seller/${id}/orders/${part}/payment`, { method: 'cash' }), 'the payment');
  await inBoth(shop, '/help', 'help', (t) => [t.help.codeLost]);
  await inBoth(shop, '/selling', 'guide', (t) => [t.guide.code4]);
  console.log('2 the phone was lost: shop and rider read what to do, staff called and wrote down whom they reached, and the order counts as handed over');

  // 3. The second order of somebody with an email address.
  const reader = await open('somebody with an email address');
  await done(caller(reader)('POST', '/api/v1/auth/email/register', { name: 'Second Order (DEMO)', email: `second.${RUN}@example.com`, password: 'seven green umbrellas', language: 'en', bot_token: 'person' }), 'the account');
  const first = await orders(reader);
  await done(caller(reader)('PUT', `/api/v1/cart/items/${offer.id}`, { quantity: 1 }), 'the cart');
  const refused = async (page, lang, says) => {
    const problem = main(page).locator('[data-checkout-problem]');
    await problem.waitFor();
    const words = await plain(problem);
    for (const one of says) expect(words.includes(one), `the refusal (${lang}) does not say "${one}": ${words}`);
    await accessible(page, `the refusal of one more order (${lang})`);
    await fits(page, `the refusal of one more order (${lang})`);
    return problem;
  };
  for (const lang of LANGS) {
    const c = WORDS[lang].checkout;
    await at(reader, lang, '/checkout');
    await main(reader).getByRole('button', { name: c.review, exact: true }).tap();
    await main(reader).getByRole('button', { name: c.place }).tap();
    const problem = await refused(reader, lang, lang === 'en' ? [`Order ${first.code} is still open.`, 'You can have one open order at a time.', 'As soon as it is handed over to you, you can order again.'] : [first.code]);
    await shot(reader, 'second-order', lang);
    const link = problem.locator(`a[href="/${lang}/orders/${first.id}"]`);
    await link.waitFor();
    if (lang === 'en') {
      await link.tap();
      await reader.waitForURL(`${BASE}/en/orders/${first.id}`);
    }
  }
  const theirs = first.seller_orders[0].id;
  await steps(theirs, 'confirm', 'ready', 'dispatch');
  const code = (await done(caller(reader)('GET', `/api/v1/me/orders/${first.id}`), 'the order')).seller_orders[0].handover_code;
  await done(asShop('POST', `/api/v1/seller/${id}/orders/${theirs}/handover`, { code }), 'the code');
  await at(reader, 'en', '/checkout');
  await main(reader).getByRole('button', { name: en.checkout.review, exact: true }).tap();
  await main(reader).getByRole('button', { name: en.checkout.place }).tap();
  await reader.waitForURL((address) => /\/en\/orders\/[0-9a-f-]{36}$/.test(address.pathname) && !address.pathname.endsWith(first.id));
  // A guest.
  const guest = await open('a guest');
  const asGuest = caller(guest);
  const typed = { recipient_name: 'Guest Demo', phone: `0917${RUN.slice(0, 6)}`, delivery_area_id: area.id, landmark: 'Behind the demo church' };
  await done(asGuest('PUT', `/api/v1/cart/items/${offer.id}`, { quantity: 1 }), 'the cart');
  const deliveries = [{ store_slug: SHOP, method: 'seller_rider' }];
  const quote = await done(asGuest('POST', '/api/v1/checkout/guest/quote?lang=en', { guest: typed, deliveries }), 'the quote');
  const placed = await done(asGuest('POST', '/api/v1/checkout/guest?lang=en', { guest: typed, deliveries, payment_method: 'cash', expected_total_santim: quote.grand_total_santim, idempotency_key: `lost-${RUN}-guest`, bot_token: 'person' }), "the guest's order");
  await done(asGuest('PUT', `/api/v1/cart/items/${offer.id}`, { quantity: 1 }), 'the cart');
  for (const lang of LANGS) {
    const c = WORDS[lang].checkout;
    await at(guest, lang, '/checkout/guest');
    await guest.fill('input[name=recipient]', typed.recipient_name);
    await guest.fill('input[name=phone]', typed.phone);
    await choosePlace(guest, 'Bole Medhanialem');
    await guest.fill('input[name=landmark]', typed.landmark);
    await main(guest).getByRole('button', { name: c.review, exact: true }).tap();
    await main(guest).getByRole('button', { name: c.place }).tap();
    const problem = await refused(guest, lang, [placed.order_code]);
    expect(await problem.locator(`a[href="/${lang}/lost-order"]`).count() === 1, 'the way to the guest\'s order is missing');
    await shot(guest, 'second-order-guest', lang);
  }
  console.log('3 the second order says which one is still open, what ends the limit and leads there; handed over, the next one goes');
  await done(caller(reader)('PUT', `/api/v1/cart/items/${offer.id}`, { quantity: 1 }), 'the cart');
  const heavy = [];
  for (const [page, path] of [[reader, '/checkout'], [guest, '/checkout/guest'], [road, '/rider'], [shop, `/seller/${id}/orders/${part}`]]) heavy.push(await weigh(browser, await page.context().storageState(), `/am${path}`));
  expect(heavy.every(({ all, script }) => all <= 210 && script <= 170), `over the page-weight budget:\n  ${heavy.map(weightOf).join('\n  ')}`);
  console.log(`  ${heavy.map(weightOf).join('; ')}`);
  // Nothing waits for the shop when the next journey comes.
  const second = await done(caller(reader)('GET', `/api/v1/me/orders/${reader.url().split('/').at(-1)}`), 'the second order');
  const { waiting } = await done(asShop('GET', `/api/v1/seller/${id}/hours`), 'what waits');
  const left = waiting.filter((one) => [second.code, placed.order_code].includes(one.order_code));
  expect(left.length === 2, `the orders that wait at the end: ${JSON.stringify(waiting)}`);
  for (const one of left) await done(asShop('POST', `/api/v1/seller/${id}/orders/${one.seller_order_id}/decline`, { reason: 'The end of the journey (DEMO)' }), 'the end');
  // Everybody was refused as the journey asked: the browser notes it.
  nothingElseWentWrong([['staff', 403], ['somebody with an email address', 409], ['somebody with an email address', 409], ['a guest', 409], ['a guest', 409]]);
  console.log('all steps passed');
} finally {
  contact('');
  await browser.close();
}
