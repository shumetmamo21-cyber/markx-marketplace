// The clock, and who is told (D-184), on a 360-pixel phone with a touch screen, in a real browser against a
// running API (8000) and web app (3000) filled by scripts/seed_demo.py (DEMO data):
//
//   MARKX_DEMO_TOTP_SECRET=... node e2e/the-clock.mjs [screenshot-folder]
//
// 1. Orders come while the shop is closed. Buyer and shop read until when they wait: until it has been open for
//    two hours. When it opens, the shop finds one message for all of them.
// 2. Goods that are packed wait at the shop: both sides read until which day, the buyer is reminded, and
//    after three days staff find them among the orders that need somebody.
// 3. An order is accepted and forgotten. Buyer, guest and shop read that it is late and what they can do, and
//    the buyer and the guest cancel it, although it is packed.
// 4. A day of rest for everybody comes: the shop is told, and says with one press that it is open.
//
// What the hours do is done by the worker's own functions, with the moment given to them. Everything in
// English and in Amharic, with the accessibility check.
import { spawnSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

import { accessible, BASE, caller, expect, fits, main, nothingElseWentWrong, PHONE, SHOPS, signIn, signInStaff, watch } from './phone.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const TOTP = process.env.MARKX_DEMO_TOTP_SECRET;
expect(TOTP, 'set MARKX_DEMO_TOTP_SECRET to the demo staff secret the seed printed');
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
    await page.screenshot({ path: `${shots}/the-clock-${name}-${device}-${lang}.png`, fullPage: true });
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
/** What the worker does, or the shop did, at another moment: `now` is so many hours from the real one. */
const inPython = (code, ...args) => {
  const run = spawnSync('uv', ['run', 'python', '-c', `import sys, uuid
from datetime import UTC, date, datetime, time, timedelta
from sqlalchemy import select, update
from markx.core import settings_store
from markx.core.db import session_scope
from markx.orders import service
from markx.orders.models import SellerOrder
from markx.sellers import opening
from markx.sellers.hours import ADDIS_ABABA
from markx.sellers.models import RestDay, Seller, SellerMember
a = sys.argv[1:]
now = datetime.now(UTC)
with session_scope() as db:
${code.split('\n').map((line) => `    ${line}`).join('\n')}`, ...args.map(String)], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(run.status === 0, `the preparation: ${run.stderr.slice(-900)}`);
  return run.stdout.trim();
};
/** The shop accepted and packed it so many hours ago. */
const packed = (part, hours) => inPython(`part = db.get(SellerOrder, uuid.UUID(a[0])); seller = db.get(Seller, part.seller_id)
member = db.scalar(select(SellerMember).where(SellerMember.seller_id == seller.id, SellerMember.is_active))
then = now - timedelta(hours=int(a[1]))
service.seller_respond(db, seller, member, part.id, accept=True, now=then)
service.mark_ready(db, seller, member, part.id, now=then)`, part, hours);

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
  const hours = (week) => done(asShop('PUT', `/api/v1/seller/${id}/hours`, { week }), 'the hours');
  const always = Array(7).fill({ open: '00:00', close: '24:00' });
  await hours(always);
  const offers = (await done(asShop('GET', `/api/v1/seller/${id}/offers?lang=en`), 'the offers')).filter((one) => one.status === 'active' && one.delivers_by_seller_rider && one.offers_shop_collection && one.available > 0 && one.price_santim < 4_000_000);
  expect(offers.length > 0, 'the demo shop has nothing that is sent and picked up');
  const [offer] = offers;
  await done(asShop('PUT', `/api/v1/seller/${id}/offers/${offer.id}/stock`, { on_hand: 20 }), 'the stock');
  const area = (await done(asShop('GET', '/api/v1/delivery/zones'), 'the areas')).flatMap((zone) => zone.areas ?? [])[0];
  let people = 0;
  const orders = async (method) => {
    people += 1;
    const page = await open(`buyer ${people}`, `09${20 + people}${RUN}`);
    const call = caller(page);
    const address = await done(call('POST', '/api/v1/me/addresses', { recipient_name: 'Selam Demo', phone: `0911${RUN}`, delivery_area_id: area.id, landmark: 'Demo building, second floor' }), 'the address');
    await done(call('PUT', `/api/v1/cart/items/${offer.id}`, { quantity: 1 }), 'the cart');
    const deliveries = [{ store_slug: SHOP, method }];
    const quote = await done(call('POST', '/api/v1/checkout/quote?lang=en', { address_id: address.id, deliveries }), 'the quote');
    const order = await done(call('POST', '/api/v1/checkout?lang=en', { address_id: address.id, deliveries, payment_method: 'cash', expected_total_santim: quote.grand_total_santim, idempotency_key: `the-clock-${RUN}-${people}` }), 'the order');
    return { page, call, order, part: order.seller_orders[0].id };
  };
  const shopPage = (part) => `/seller/${id}/orders/${part}`;

  // 1. The orders of the night: the shop is closed for two hours around now, on every day.
  const local = new Date(Date.now() + 3 * 3_600_000);
  const minutes = local.getUTCHours() * 60 + local.getUTCMinutes();
  const clock = (at) => `${String(Math.floor(at / 60)).padStart(2, '0')}:${String(at % 60).padStart(2, '0')}`;
  const [shut, opens] = minutes < 1_290 ? [Math.max(minutes - 30, 1), minutes + 60] : [minutes - 30, 1_440];
  // Open before it and after it; near midnight it opens with the next day.
  const day = opens < 1_410 ? { open: '00:00', close: '24:00', break_from: clock(shut), break_to: clock(opens) } : { open: '00:00', close: clock(shut) };
  await hours(Array(7).fill(day));
  const [night, more] = [await orders('seller_rider'), await orders('seller_rider')];
  const due = new Date(night.order.seller_orders[0].response_deadline).getTime() - Date.now();
  expect(due > 110 * 60_000, `an order of the night has only ${Math.round(due / 60_000)} minutes`);
  await inBoth(night.page, `/orders/${night.order.id}`, 'night-buyer', (t) => pieces(t.opening.opensAndAnswers).slice(0, 1));
  await inBoth(shop, shopPage(night.part), 'night-shop', (t) => [pieces(t.seller.answerBy)[0]].filter(Boolean));
  inPython(`until = db.get(SellerOrder, uuid.UUID(a[0])).response_deadline
opening.tell_what_waited(db, until - timedelta(minutes=119))`, night.part);
  await inBoth(shop, '/account?show=messages', 'night-message', (t) => pieces(t.notifications.seller_orders_waited).slice(0, 1));
  await hours(always);
  console.log('1 orders of the night wait until two hours after the opening, and one message says how many there are');

  // 2. Goods that wait at the shop.
  const waits = await orders('shop_collection');
  packed(waits.part, 80);
  await inBoth(waits.page, `/orders/${waits.order.id}`, 'pick-up-buyer', (t) => [...pieces(t.orders.keptUntil), t.orders.pickUpTitle]);
  await inBoth(shop, shopPage(waits.part), 'pick-up-shop', (t) => pieces(t.seller.keptUntil));
  // It is closed at noon, when the reminders go out: they say until when (D-186).
  await hours(Array(7).fill({ open: '00:00', close: '24:00', break_from: '11:00', break_to: '14:00' }));
  inPython(`service.remind_of_the_last_days(db, datetime.combine(now.astimezone(ADDIS_ABABA).date(), time(12), ADDIS_ABABA))
service.remind_of_the_last_days(db, datetime.combine(now.astimezone(ADDIS_ABABA).date() + timedelta(days=8), time(12), ADDIS_ABABA))`);
  await hours(always);
  await inBoth(waits.page, '/account?show=messages', 'pick-up-message', (t) => [pieces(t.notifications.order_pick_up_waits)[1] ?? pieces(t.notifications.order_pick_up_waits)[0], pieces(t.notifications.closedUntil)[0]]);
  const staff = await (await browser.newContext(PHONE)).newPage();
  watch(staff, 'staff');
  await signInStaff(staff, TOTP);
  await inBoth(staff, '/admin/orders', 'staff-desk', (t) => [pieces(t.desk.reason_not_picked_up)[0]]);
  console.log('2 goods that wait at the shop: until which day, a reminder, and the list of staff');

  // 3. Accepted and forgotten.
  const late = await orders('seller_rider');
  packed(late.part, 30);
  await inBoth(late.page, `/orders/${late.order.id}`, 'late-buyer', (t) => [t.orders.late, ...pieces(t.orders.keptUntil)], (t) => [pieces(t.orders.expected)[0]]);
  await inBoth(shop, shopPage(late.part), 'late-shop', (t) => [t.seller.late]);
  const guest = await open('a guest');
  const typed = { recipient_name: 'Guest Demo', phone: `0918${RUN}`, delivery_area_id: area.id, landmark: 'Behind the demo church' };
  const asGuest = caller(guest);
  await done(asGuest('PUT', `/api/v1/cart/items/${offer.id}`, { quantity: 1 }), 'the cart');
  const deliveries = [{ store_slug: SHOP, method: 'seller_rider' }];
  const quote = await done(asGuest('POST', '/api/v1/checkout/guest/quote?lang=en', { guest: typed, deliveries }), 'the quote');
  const placed = await done(asGuest('POST', '/api/v1/checkout/guest?lang=en', { guest: typed, deliveries, payment_method: 'cash', expected_total_santim: quote.grand_total_santim, idempotency_key: `the-clock-${RUN}-guest`, bot_token: 'person' }), "the guest's order");
  const track = placed.tracking_path.replace('/api/v1', '');
  const theirs = (await done(asGuest('GET', `/api/v1${track}`), "the guest's page")).seller_orders[0].id;
  packed(theirs, 30);
  await inBoth(guest, track, 'late-guest', (t) => [t.orders.late], (t) => [pieces(t.orders.expected)[0]]);
  for (const [page, path] of [[late.page, `/orders/${late.order.id}`], [guest, track]]) {
    await page.goto(`${BASE}/en${path}`, { waitUntil: 'networkidle' });
    await main(page).getByRole('button', { name: /^Cancel/ }).first().tap();
    await main(page).getByRole('button', { name: /^Yes/ }).first().tap();
    await main(page).getByText(en.orders.late).waitFor({ state: 'detached' });
  }
  await inBoth(late.page, `/orders/${late.order.id}`, 'late-cancelled', (t) => [t.orders.reason_cancelled_late]);
  console.log('3 an order that was forgotten: late, and cancelled although it was packed, by a buyer and by a guest');

  // 4. A day of rest.
  const rest = inPython(`d = now.astimezone(ADDIS_ABABA).date() + timedelta(days=5)
from markx.accounts.models import StaffMember
from markx.audit.service import Actor
opening.say_rest_day(db, Actor(type='user', user_id=db.scalar(select(StaffMember.user_id))), d, name_en='Christmas (DEMO)', name_am='ገና (ናሙና)')
opening.tell_of_rest_days(db, datetime.combine(now.astimezone(ADDIS_ABABA).date(), time(12), ADDIS_ABABA))
print(d.isoformat())`);
  await inBoth(shop, '/account?show=messages', 'rest-message', (t) => [pieces(t.notifications.seller_rest_day)[0]]);
  await inBoth(shop, `/seller/${id}/hours`, 'rest-hours', (t) => [t.hours.restOpen]);
  await main(shop).getByRole('button', { name: /We are open on/ }).first().tap();
  await main(shop).getByRole('button', { name: /We rest too/ }).first().waitFor();
  inPython(`db.execute(update(RestDay).where(RestDay.day == date.fromisoformat(a[0])).values(is_active=False))`, rest);
  console.log('4 a day of rest is said a week before, and one press says that the shop is open');

  await inBoth(shop, '/help', 'help', (t) => [t.help.deliveryLate, pieces(t.help.noAnswerClock)[1]]);
  await inBoth(shop, '/selling', 'guide', (t) => [t.guide.answerRest, t.guide.packLate]);
  for (const one of [night, more]) await done(one.call('POST', `/api/v1/me/orders/${one.order.id}/seller-orders/${one.part}/cancel`, {}), 'the end');
  nothingElseWentWrong([]);
  console.log('all steps passed');
} finally {
  await browser.close();
}
