// Bills and settled problems stay fair (D-189), on a 360-pixel phone with a touch screen, in a real browser
// against a running API (8000) and web app (3000) filled by scripts/seed_demo.py (DEMO data):
//
//   MARKX_DEMO_TOTP_SECRET=... node e2e/fair-and-settled.mjs [screenshot-folder]
//
// 1. A bill has stopped a shop's new orders: its page says since when, and what starts them again. Staff
//    give more time for it, until a day, with a word: new orders go on at once, and the shop reads both.
// 2. Staff write a part down as people type an amount ("500 ብር"); "1.500" could mean two things and is
//    not guessed: the page says how to write it. The first part gives days for the rest. Once they are
//    over, a later part starts nothing again, and the shop reads that.
// 3. A shop types a price: what cannot be read is refused beside the field, and "18,500 ብር" is saved.
// 4. A shop whose goods are often wrong stands in "Shops to call" with its numbers. From there staff go to
//    all its problems, with how each ended; and the shop's own page says how its orders ended.
//
// Everything in English and in Amharic, with the accessibility check. It leaves a paid bill and some orders
// that ended with a problem.
import { spawnSync } from 'node:child_process';
import { randomBytes, randomInt } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

import { accessible, BASE, caller, expect, findOffers, fits, main, nothingElseWentWrong, PHONE, SHOPS, signIn, until, watch } from './phone.mjs';
import { unusedCode } from './staff-code.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const TOTP = process.env.MARKX_DEMO_TOTP_SECRET;
expect(TOTP, 'set MARKX_DEMO_TOTP_SECRET to the demo staff secret the seed printed');
const LANGS = ['am', 'en'];
const WORDS = Object.fromEntries(LANGS.map((lang) => [lang, JSON.parse(readFileSync(new URL(`../messages/${lang}.json`, import.meta.url), 'utf8'))]));
const { en } = WORDS;
const button = (part, name) => part.getByRole('button', { name, exact: true });
/** The words of a text before the first thing that is filled in, or after the last. */
const begins = (words) => words.split('{')[0].trim();
const ends = (words) => words.split('}').at(-1).trim();

/** On a phone and on a computer. */
const shot = async (page, name, lang) => {
  if (!shots) return;
  await page.addStyleTag({ content: '.bottom-bar { position: static !important; }' });
  for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
    await page.setViewportSize(size);
    await page.waitForTimeout(200);
    await page.screenshot({ path: `${shots}/fair-and-settled-${name}-${device}-${lang}.png`, fullPage: true });
  }
};
const at = (page, lang, path) => page.goto(`${BASE}/${lang}${path}`, { waitUntil: 'networkidle' });
/** The page in both languages: what it says, the accessibility check, its width, and its picture. */
const inBoth = async (page, path, name, says, then = async () => {}) => {
  for (const lang of LANGS) {
    await at(page, lang, path);
    await then(WORDS[lang]);
    const words = await main(page).innerText();
    for (const part of says(WORDS[lang])) expect(words.includes(part), `${name} (${lang}) does not say "${part}": ${words.slice(0, 1800)}`);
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

/** What only time or the worker does, on the demo database. */
function inTheApi(code, ...values) {
  const run = spawnSync('uv', ['run', 'python', '-c', `import json, sys
from datetime import UTC, date, datetime, timedelta
from sqlalchemy import select, update
from markx import registry
from markx.billing import service as billing
from markx.billing.models import SellerBill
from markx.core.db import session_scope
from markx.sellers.models import Store
now = datetime.now(UTC)
with session_scope() as db:
${code.split('\n').map((line) => `    ${line}`).join('\n')}`, ...values], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(run.status === 0, `the demo data: ${run.stderr.slice(-800)}`);
  return JSON.parse(run.stdout.trim().split('\n').at(-1) || 'null');
}
const SHOP = 'piassa-electronics';
// A month of long ago that no other journey bills.
const month = `${2000 + randomInt(20)}-0${randomInt(1, 10)}-01`;
/** A bill of 1,200 birr that is three weeks past its day; the worker reminds of it and stops the shop. */
const lateBill = () => inTheApi(`shop = db.scalar(select(Store.seller_id).where(Store.slug == "${SHOP}"))
due = now - timedelta(days=21)
bill = SellerBill(seller_id=shop, month=date.fromisoformat(sys.argv[1]), status="sent", sales_santim=4_000_000, fees_santim=120_000, reversals_santim=0, credit_santim=0, total_santim=120_000, sent_at=due - timedelta(days=14), due_at=due)
db.add(bill)
db.flush()
billing.remind_and_pause(db, now)
print(json.dumps({"shop": str(shop), "id": str(bill.id), "number": bill.number, "stopped": bill.paused_at is not None}))`, month);
/** Its last day is over: what staff gave, and the days for the rest. */
const daysAreOver = (bill) => inTheApi(`over = now - timedelta(hours=1)
db.execute(update(SellerBill).where(SellerBill.id == sys.argv[1]).values(rest_due_at=over, no_pause_before=over, more_time_at=None))
billing.remind_and_pause(db, now)
print(json.dumps(db.scalar(select(SellerBill.paused_at).where(SellerBill.id == sys.argv[1])) is not None))`, bill);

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
  const staff = await (await browser.newContext(PHONE)).newPage();
  watch(staff, 'staff');
  await staff.goto(`${BASE}/en/admin/sign-in`);
  await staff.fill('input[name=phone]', '0911000900');
  await staff.fill('input[name=password]', process.env.MARKX_DEMO_STAFF_PASSWORD || 'demo-only-staff-password-1');
  await staff.fill('input[name=totp]', await unusedCode(TOTP));
  await staff.getByRole('button', { name: 'Sign in' }).tap();
  await staff.waitForURL(/\/en\/admin(?!\/sign-in)/);
  const asStaff = caller(staff);
  // What a journey that stopped in the middle left unpaid would stop the shop too.
  const leftOver = (await done(asStaff('GET', '/api/v1/admin/bills?status=sent'), 'the bills')).bills.filter((one) => one.shop_name.startsWith('Piassa') && one.total_santim > 0);
  for (const left of leftOver) {
    if (left.claim) await done(asStaff('POST', `/api/v1/admin/bills/${left.id}/answer`, { claim_id: left.claim.id, found: 'nothing', words: 'Left over (DEMO).' }), 'a bill that was left');
    await done(asStaff('POST', `/api/v1/admin/bills/${left.id}/paid`, { method: 'telebirr' }), 'a bill that was left');
  }

  const setting = '/api/v1/admin/settings/billing.markx_payment_details';
  const { value: where } = (await done(asStaff('GET', '/api/v1/admin/settings'), 'the settings')).find((one) => one.key === 'billing.markx_payment_details');
  await done(asStaff('PUT', setting, { value: 'telebirr 0911 000 000, MarkX (DEMO)' }), 'where shops pay');

  // 1. Stopped, and more time.
  const bill = lateBill();
  expect(bill.stopped, 'the bill has not stopped the shop');
  const owner = await open('the shop', SHOPS[SHOP], '/en/seller');
  const asShop = caller(owner);
  const page = `/seller/${bill.shop}/bills/${bill.id}`;
  await inBoth(owner, page, 'stopped', ({ billPay: p }) => [begins(p.stops), ends(p.stops), p.stopsSay]);
  const desk = `/admin/bills/${bill.id}`;
  const form = main(staff).locator('[data-give-time]');
  await inBoth(staff, desk, 'staff-gives-time', ({ admin: a }) => [a.billMoreTimeLead, a.billMoreTimeDay, a.billMoreTimeHint], ({ admin: a }) => form.getByText(a.billMoreTime, { exact: true }).tap());
  const last = await form.locator('input[type=date]').getAttribute('max');
  await form.locator('input[type=date]').fill(last);
  await form.getByLabel(en.admin.billMoreTimeWords).fill('Your new goods come next week (DEMO).');
  await button(form, en.admin.billMoreTimeGive).tap();
  await staff.waitForFunction((words) => document.activeElement?.textContent === words, en.admin.billMoreTimeGiven);
  await inBoth(staff, desk, 'staff-gave-time', ({ admin: a }) => [a.billMoreTimeBefore, 'Your new goods come next week (DEMO).']);
  await inBoth(owner, page, 'more-time', ({ billPay: p }) => [begins(p.moreTime), 'Your new goods come next week (DEMO).', p.moreTimeHolds, ends(p.stopsFrom)]);
  const paused = async () => (await done(asShop('GET', `/api/v1/seller/${bill.shop}/bills`), 'the bills')).orders_paused_since;
  expect(await paused() === null, 'new orders are still stopped although staff gave more time');
  console.log('1 a bill that stopped a shop says so; staff give more time with a word; new orders go on, and the shop reads until when and why; English and Amharic');

  // 2. Parts, as people type them.
  const writes = async (amount) => {
    await at(staff, 'en', desk);
    await main(staff).getByLabel(en.admin.billAmount).fill(amount);
    await button(main(staff), en.admin.billWriteDown).tap();
  };
  await writes('1.500');
  await main(staff).getByText(en.apiErrors.bill_payment_amount).waitFor();
  await writes('500 ብር');
  await main(staff).getByText('Left to pay: ETB 700').waitFor();
  await inBoth(owner, page, 'first-part', ({ billPay: p }) => [begins(p.left), '700', begins(p.moreTime)]);
  expect(daysAreOver(bill.id), 'the days for the rest are over, and the bill stops nothing');
  await writes('1 birr');
  await main(staff).getByText('Left to pay: ETB 699').waitFor();
  expect(await paused() !== null, 'a later part has started new orders again');
  await inBoth(owner, page, 'later-part', ({ billPay: p }) => ['699', begins(p.stops), p.stopsSay]);
  // Said wrongly by the shop too: the page says how to write it.
  await at(owner, 'en', page);
  await button(main(owner), en.billPay.havePaid).tap();
  await main(owner).getByLabel(en.billPay.amount).fill('1.500');
  await main(owner).getByLabel(en.billPay.reference).fill(`FAIR${bill.number}`);
  await button(main(owner), en.billPay.send).tap();
  await main(owner).getByText(en.billPay.badAmount).waitFor();
  await main(owner).getByLabel(en.billPay.amount).fill(' 699 birr ');
  await button(main(owner), en.billPay.send).tap();
  await main(owner).locator('[data-bill-said=looking]').waitFor();
  expect(await paused() === null, '"I have paid" did not start new orders again');
  await at(staff, 'en', desk);
  await button(main(staff), 'All of it is here: ETB 699').tap();
  await main(staff).locator('[data-bill-claim]').waitFor({ state: 'detached' });
  await main(staff).getByText(en.seller.billStage_paid, { exact: true }).waitFor();
  console.log('2 amounts are read as people type them, and one that could mean two things is not guessed; only the first part gives days, a later one starts nothing again; English and Amharic');

  // 3. A price.
  await at(owner, 'en', `/seller/${bill.shop}/offers`);
  const row = main(owner).getByRole('listitem').filter({ has: owner.getByLabel(en.seller.price, { exact: true }) }).first();
  const price = row.getByLabel(en.seller.price, { exact: true });
  const before = await price.inputValue();
  for (const lang of LANGS) {
    await at(owner, lang, `/seller/${bill.shop}/offers`);
    const field = main(owner).locator('input[name=price]').first();
    await field.fill('1.500');
    const said = await field.evaluate((element) => element.validationMessage);
    expect(said === WORDS[lang].apiErrors.amount_unclear, `what cannot be read is not said beside the field (${lang}): ${said}`);
    // It stands below the field too, once it was left, and until it can be read.
    await field.blur();
    await main(owner).locator('[data-birr-problem]').getByText(said).waitFor();
    expect(await field.getAttribute('aria-invalid') === 'true', `the field is not marked as wrong (${lang})`);
    await accessible(owner, `a price that cannot be read (${lang})`);
    await fits(owner, `a price that cannot be read (${lang})`);
    await shot(owner, 'price', lang);
    await field.fill('12,50');
    expect(await field.evaluate((element) => element.validationMessage) === said, `"12,50" is taken for a price (${lang})`);
    await field.fill('12,500');
    expect(await main(owner).locator('[data-birr-problem]').count() === 0, `the sentence stays although the price can be read (${lang})`);
  }
  await at(owner, 'en', `/seller/${bill.shop}/offers`);
  await price.fill('18,500 ብር');
  await button(row, en.seller.save).tap();
  await row.getByText(en.seller.saved).waitFor();
  const offers = await done(asShop('GET', `/api/v1/seller/${bill.shop}/offers`), 'the offers');
  expect(offers.some((one) => one.price_santim === 1_850_000), '"18,500 ብር" was not saved as 18,500 birr');
  await owner.waitForLoadState('networkidle');
  await price.fill(before);
  await button(row, en.seller.save).tap();
  await until(owner, (was) => [...document.querySelectorAll('input[name=price]')].some((one) => one.value === was), before, 'the price was not put back');
  await owner.waitForLoadState('networkidle');
  console.log('3 a price is typed as people write it; one that cannot be read is refused beside the field, with how to write it; English and Amharic');

  // 4. Goods that are often wrong.
  const buyer = await open('the buyer', `0914${String(randomInt(1e6)).padStart(6, '0')}`);
  const asBuyer = caller(buyer);
  const { store, offers: [offer] } = await findOffers(asBuyer, (own) => own.slice(0, 1));
  const seller = store === SHOP ? owner : await open('the shop with wrong goods', SHOPS[store], '/en/seller');
  const sells = caller(seller);
  const shopId = (await done(sells('GET', '/api/v1/me'), 'the shop')).sellers.find((one) => one.store_slug === store).seller_id;
  const shelf = async () => (await done(sells('GET', `/api/v1/seller/${shopId}/offers`), 'the stock')).find((one) => one.id === offer.id);
  const had = (await shelf()).on_hand;
  await done(sells('PUT', `/api/v1/seller/${shopId}/offers/${offer.id}/stock`, { on_hand: had + 60 }), 'the stock');
  const area = (await done(asBuyer('GET', '/api/v1/delivery/zones'), 'the areas')).find((zone) => zone.areas.length).areas[0];
  await done(asBuyer('POST', '/api/v1/me/addresses', { recipient_name: 'Abebe (DEMO)', phone: '0911445566', delivery_area_id: area.id, landmark: 'Behind the demo mall' }), 'the address');
  const address = (await done(asBuyer('GET', '/api/v1/me/addresses'), 'the addresses'))[0].id;
  const deliveries = [{ store_slug: store, method: 'seller_rider' }];
  const endsBadly = async (decision, more = {}) => {
    await done(asBuyer('PUT', `/api/v1/cart/items/${offer.id}`, { quantity: 1 }), 'the cart');
    const quote = await done(asBuyer('POST', '/api/v1/checkout/quote', { address_id: address, deliveries }), 'the quote');
    const order = await done(asBuyer('POST', '/api/v1/checkout', { address_id: address, deliveries, payment_method: 'cash', expected_total_santim: quote.grand_total_santim, idempotency_key: `journey-fair-${randomBytes(9).toString('hex')}` }), 'the order');
    const part = order.seller_orders[0].id;
    const route = `/api/v1/seller/${shopId}/orders/${part}`;
    for (const [step, body] of [['confirm', {}], ['ready', {}], ['dispatch', { rider_name: 'Demo Rider', rider_phone: null }]]) await done(sells('POST', `${route}/${step}`, body), step);
    const { handover_code: code } = (await done(asBuyer('GET', `/api/v1/me/orders/${order.id}`), 'the order')).seller_orders[0];
    await done(sells('POST', `${route}/handover`, { code }), 'the goods');
    await done(asBuyer('POST', `/api/v1/me/orders/${order.id}/seller-orders/${part}/problem`, { problem_type: 'damaged', description: 'The box was wet (DEMO).' }), 'the problem');
    await done(asStaff('POST', `/api/v1/admin/orders/seller-orders/${part}/resolve-problem`, { decision, reason: 'The photo shows it (DEMO).', ...more }), 'the decision');
  };
  const listed = async () => (await done(asStaff('GET', '/api/v1/admin/offers/shops-to-call'), 'the list')).shops.find((one) => one.seller_id === shopId)?.wrong_goods;
  await endsBadly('another_piece');
  await endsBadly('part_back', { amount_santim: 30_000 });
  await endsBadly('seller_refunded');
  // Other journeys may have sold much of this shop's: more than one order in five has to be a bad one.
  for (let more = 0; !(await listed()); more += 1) {
    expect(more < 40, 'the shop never stands in "Shops to call"');
    await endsBadly('another_piece');
  }
  const numbers = await listed();
  const line = main(staff).locator('[data-shops-to-call] li').filter({ has: staff.locator('[data-wrong-goods]') }).first();
  await inBoth(staff, '/admin/shops-to-call', 'shops-to-call', ({ admin: a }) => [a.toCallTitle, begins(a.toCallWrong), a.toCallProblems]);
  expect((await line.innerText()).includes(`Of the ${numbers.delivered} orders`), `the numbers of the shop: ${await line.innerText()}`);
  await line.getByRole('link', { name: en.admin.toCallProblems }).tap();
  await staff.waitForURL(`${BASE}/en/admin/problems?shop=${shopId}`);
  await inBoth(staff, `/admin/problems?shop=${shopId}`, 'problems-of-the-shop', ({ admin: a }) => [begins(a.problemsOfShop), a.problemsOfShopLead, ends(a.problemEnded_another_piece), '300'].filter(Boolean));
  await inBoth(staff, `/admin/sellers/${shopId}`, 'how-orders-ended', ({ admin: a }) => [a.endedTitle, begins(a.endedAll), begins(a.endedPart), begins(a.endedPiece), begins(a.endedBack)]);
  const now = (await shelf());
  await done(sells('PUT', `/api/v1/seller/${shopId}/offers/${offer.id}/stock`, { on_hand: Math.max(had, now.on_hand - now.available) }), 'the stock');
  console.log('4 a shop whose goods are often wrong is to be called, with its numbers and the way to its problems; its own page says how its orders ended; English and Amharic');
  await done(asStaff('PUT', setting, { value: where }), 'where shops pay');
  nothingElseWentWrong([]);
  console.log('fair and settled: all steps passed');
} finally {
  await browser.close();
}
