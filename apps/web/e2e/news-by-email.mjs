// News of an order by email, for whoever has no Telegram (D-166), in a real browser against a
// running API (8000) and web app (3000) filled by scripts/seed_demo.py (DEMO data). The API needs
// the test-only values of the journeys `telegram-connection` and `email-links` together, and so
// does this one, which plays the mail server; nothing leaves this machine:
//
//   MARKX_TELEGRAM_…=… MARKX_EMAIL_…=… MARKX_DEMO_TOTP_SECRET=… node e2e/news-by-email.mjs [screenshot-folder]
//
// 1. A buyer whose address nobody confirmed orders something: the page of the order says that MarkX
//    cannot tell them, with two buttons, and so does the first page of the shop's Seller centre.
// 2. Both confirm an address. The note is gone, and the next order goes to each by email: once, in
//    the language of the account, with one button to the order, and nothing about the buyer.
// 3. The shop opens the order from the email, signs in on the way, and accepts; the buyer reads that
//    by email. A new order that was answered meanwhile is not told any more.
// 4. The part of the emails for such news is used up: it stands in MarkX, and "Operations" says how
//    many could not be sent.
//
// English and Amharic, axe, 320 pixels, letters twice as large. Names and addresses are made up.
import { spawnSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

import { playMailServer } from './mail.mjs';
import { accessible, BASE, caller, expect, findOffers, fits, letters, main, nothingElseWentWrong, PHONE, same, SHOPS, signIn, signInStaff, watch } from './phone.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const RUN = `${randomInt(1e7, 1e8)}`;
const PASSWORD = 'a made-up journey password';
const words = Object.fromEntries(['en', 'am'].map((lang) => [lang, JSON.parse(readFileSync(new URL(`../messages/${lang}.json`, import.meta.url), 'utf8'))]));
const DESKTOP = { width: 1280, height: 900 };
const LANDMARK = 'Behind the demo mall, the green gate';

function python(script, ...args) {
  const done = spawnSync('uv', ['run', 'python', '-c', `import sys
from sqlalchemy import text
from markx.core import settings_store
from markx.core.db import session_scope
with session_scope() as db:
    ${script}`, ...args], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(done.status === 0, `the database: ${done.stderr.slice(-600)}`);
  return done.stdout.trim();
}
const setting = (value, name = 'email.daily_order_news') => python('settings_store.set_setting(db, sys.argv[2], int(sys.argv[1]))', `${value}`, name);

const mail = await playMailServer();
// One pass asks for the emails, the next one hands them over.
const news = () => [...mail.deliver(), ...mail.deliver()];
const browser = await chromium.launch();
let shopPhone = null;
// One buyer with several open orders (AD-13 lets a new one have a single one; tested in tests/api).
const OPEN_ORDERS = 'risk.new_account_max_open_orders';
try {
  setting(9, OPEN_ORDERS);
  const open = async (who, more = {}) => {
    const page = await (await browser.newContext({ ...PHONE, ...(shots ? { deviceScaleFactor: 2 } : {}), ...more })).newPage();
    watch(page, who);
    return page;
  };
  const done = async (answer, what) => {
    const { status, body } = await answer;
    expect(status >= 200 && status < 300, `${what}: ${status} ${JSON.stringify(body)}`);
    return body;
  };
  const both = async (page, name) => {
    if (!shots) return;
    for (const [device, size] of [['desktop', DESKTOP], ['phone', PHONE.viewport]]) {
      await page.setViewportSize(size);
      await page.waitForTimeout(300);
      await page.screenshot({ path: `${shots}/news-by-email-${name.replace('DEVICE', device)}.png` });
    }
    await page.setViewportSize(PHONE.viewport);
  };
  /** A page in both languages; `check` it, and it is held to the usual measures. */
  const page = async (at, path, name, check) => {
    for (const lang of ['am', 'en']) {
      await at.goto(`${BASE}/${lang}${path}`, { waitUntil: 'networkidle' });
      await check(lang);
      await accessible(at, `${name} (${lang})`);
      await at.setViewportSize({ width: 320, height: 640 });
      await fits(at, `${name}, 320 pixels`);
      await at.setViewportSize(PHONE.viewport);
      await letters(at, 2);
      await fits(at, `${name}, letters twice as large`);
      await letters(at, 1);
      await both(at, `${name.replaceAll(' ', '-')}-DEVICE-${lang}`);
    }
  };
  const note = (at) => main(at).locator('[aria-labelledby=no-news]');
  const saysSo = (at, who, email) => async (lang) => {
    const r = words[lang].reach;
    await note(at).getByRole('heading', { name: r.title }).waitFor();
    await note(at).getByText(r[who]).waitFor();
    const links = await note(at).getByRole('link').evaluateAll((all) => all.map((one) => [one.textContent, new URL(one.href).pathname + new URL(one.href).search + new URL(one.href).hash]));
    expect(same(links, [[r[email], `/${lang}/account?show=security#sign-in-ways`], [r.connect, `/${lang}/account?show=security#telegram`]]), `the two buttons: ${JSON.stringify(links)}`);
  };
  const confirms = async (call, address) => {
    const { link } = mail.deliver().find((one) => one.to === address && one.link?.includes('/confirm-email#')) ?? {};
    expect(link, `no email that confirms ${address}`);
    await done(call('POST', '/api/v1/me/email/confirm', { token: link.split('#')[1] }), 'confirming the address');
  };

  // 0. A buyer with an email address, and an order.
  const buyer = await open('the buyer');
  await buyer.goto(`${BASE}/en`);
  const asBuyer = caller(buyer);
  const buyersMail = `buyer.${RUN}@example.com`;
  await done(asBuyer('POST', '/api/v1/auth/email/register', { name: 'Sara (DEMO)', email: buyersMail, password: PASSWORD, language: 'en' }), 'the account');
  const phone = `0911${RUN.slice(0, 6)}`;
  const area = (await done(asBuyer('GET', '/api/v1/delivery/zones'), 'the areas')).find((zone) => zone.areas.length).areas[0];
  const address = await done(asBuyer('POST', '/api/v1/me/addresses', { recipient_name: `Demo Buyer ${RUN}`, phone, delivery_area_id: area.id, landmark: LANDMARK }), 'the address');
  const { store, offers } = await findOffers(asBuyer, (own) => own.slice(0, 1));
  shopPhone = SHOPS[store];
  let number = 0;
  const orders = async () => {
    number += 1;
    await done(asBuyer('PUT', `/api/v1/cart/items/${offers[0].id}`, { quantity: 1 }), 'the cart');
    const deliveries = [{ store_slug: store, method: 'seller_rider' }];
    const quote = await done(asBuyer('POST', '/api/v1/checkout/quote?lang=en', { address_id: address.id, deliveries }), 'the quote');
    const order = await done(asBuyer('POST', '/api/v1/checkout?lang=en', { address_id: address.id, deliveries, payment_method: 'cash', expected_total_santim: quote.grand_total_santim, idempotency_key: `journey-news-by-email-${RUN}-${number}` }), 'the order');
    return { ...order, part: order.seller_orders[0].id };
  };
  const first = await orders();

  // 1. Neither can be told, and both read so.
  await page(buyer, `/orders/${first.id}`, 'the order', saysSo(buyer, 'buyer', 'confirmEmail'));
  await note(buyer).getByRole('link', { name: words.en.reach.confirmEmail }).tap();
  await buyer.waitForURL(/account\?show=security#sign-in-ways/);
  await buyer.locator('#sign-in-ways').getByText(buyersMail).first().waitFor();
  const shop = await open('the shop');
  await shop.goto(`${BASE}/en/sign-in?next=/en/cart`);
  await signIn(shop, shopPhone);
  await shop.waitForURL(`${BASE}/en/cart`);
  const asShop = caller(shop);
  await done(asShop('PATCH', '/api/v1/me', { language: 'am' }), 'the language');
  const sellerId = (await asShop('GET', '/api/v1/me')).body.sellers.find((one) => one.store_slug === store).seller_id;
  await page(shop, `/seller/${sellerId}`, 'the shop', saysSo(shop, 'shop', 'addEmail'));
  console.log('1 whoever MarkX cannot tell reads it on the order and in the Seller centre, with two buttons');

  // 2. Both confirm an address, and hear of the next order by email.
  await confirms(asBuyer, buyersMail);
  const shopsMail = `shop.${RUN}@example.com`;
  await done(asShop('POST', '/api/v1/me/email', { email: shopsMail, password: PASSWORD }), "the shop's address");
  await confirms(asShop, shopsMail);
  news(); // what is left of the first order
  for (const [at, path] of [[buyer, `/en/orders/${first.id}`], [shop, `/am/seller/${sellerId}`]]) {
    await at.goto(`${BASE}${path}`, { waitUntil: 'networkidle' });
    await main(at).waitFor();
    expect(await note(at).count() === 0, `the note stays on ${path}`);
  }
  const second = await orders();
  const told = news();
  const toShop = told.filter((one) => one.to === shopsMail), toBuyer = told.filter((one) => one.to === buyersMail);
  expect(toShop.length === 1 && toBuyer.length === 1, `one email each: ${JSON.stringify(told.map((one) => [one.to, one.subject]))}`);
  expect(toShop[0].subject === `MarkX: አዲስ ትዕዛዝ ${second.code}፦ እባክዎ መልስ ይስጡ`, `to the shop: ${toShop[0].subject}`);
  expect(toBuyer[0].subject === `MarkX: Your order ${second.code} was sent to the shop`, `to the buyer: ${toBuyer[0].subject}`);
  const button = (one) => [...one.html.matchAll(/<a href="([^"]+)" style="display:inline-block/g)].map(([, to]) => to);
  expect(same(button(toShop[0]), [`${BASE}/am/seller/${sellerId}/orders/${second.part}`]), `the shop's button: ${button(toShop[0])}`);
  expect(same(button(toBuyer[0]), [`${BASE}/en/orders/${second.id}`]), `the buyer's button: ${button(toBuyer[0])}`);
  for (const one of told) for (const never of [RUN.slice(0, 6), 'Demo Buyer', 'green gate', 'Sara']) expect(![one.subject, one.text, one.html.replaceAll(one.to, '')].some((part) => part.includes(never)), `an email says “${never}”`);
  const mailbox = await open('the mailbox');
  for (const [who, one, lang] of [['shop', toShop[0], 'am'], ['buyer', toBuyer[0], 'en']]) {
    await mailbox.setContent(one.html);
    await accessible(mailbox, `the email to the ${who}`);
    await fits(mailbox, `the email to the ${who}`);
    await both(mailbox, `mail-${who}-DEVICE-${lang}`);
  }
  expect(news().length === 0, 'an email goes out twice');
  console.log('2 each hears of the next order by email, once, in their language, with one button and nothing about the buyer');

  // 3. From the email to the order: another phone, where nobody is signed in.
  const another = await open("the shop's other phone");
  await another.goto(button(toShop[0])[0]);
  await another.waitForURL(/\/am\/sign-in\?next=/);
  await done(caller(another)('POST', '/api/v1/auth/otp/request', { phone: shopPhone, language: 'am' }), 'the code');
  const code = (await caller(another)('GET', `/api/v1/dev/sms-inbox?phone=${shopPhone}`)).body.at(-1).text.match(/\b\d{6}\b/)[0];
  await done(caller(another)('POST', '/api/v1/auth/otp/verify', { phone: shopPhone, code }), 'signing in');
  await another.goto(new URL(new URL(another.url()).searchParams.get('next'), BASE).href);
  await another.waitForURL(`**/am/seller/${sellerId}/orders/${second.part}`);
  await main(another).getByText(second.code).first().waitFor();
  await done(caller(another)('POST', `/api/v1/seller/${sellerId}/orders/${second.part}/confirm`, {}), 'accepting');
  const third = await orders();
  await done(asShop('POST', `/api/v1/seller/${sellerId}/orders/${third.part}/confirm`, {}), 'accepting at once');
  const later = news();
  expect(same(later.map((one) => [one.to, one.subject]), [second, third].map(({ code }) => [buyersMail, `MarkX: The shop accepted order ${code}`])), `after the answers: ${JSON.stringify(later.map((one) => one.subject))}`);
  console.log('3 the button leads to the order, the buyer hears of the answer, and what was answered is not told any more');

  // 4. The part is used up.
  setting(1);
  const cancels = (order) => done(asBuyer('POST', `/api/v1/me/orders/${order.id}/seller-orders/${order.part}/cancel`, { reason: null }), 'cancelling');
  await cancels(first);
  const fourth = await orders();
  expect(news().length === 0, 'an email goes out although their part is used up');
  setting(120);
  const staff = await open('the staff');
  const refused = await signInStaff(staff, process.env.MARKX_DEMO_TOTP_SECRET);
  const { news_by_email: counted } = (await caller(staff)('GET', '/api/v1/admin/ops/status')).body;
  expect(counted.no_room >= 3 && counted.sent >= 4 && counted.limit === 120, `counted: ${JSON.stringify(counted)}`);
  await page(staff, '/admin/ops', 'operations', async (lang) => {
    const a = words[lang].admin;
    const part = main(staff).locator('section[aria-labelledby=news-by-email]');
    await part.getByRole('heading', { name: a.newsMailTitle }).waitFor();
    await part.getByText(a.newsMailNoRoom.replace('{count}', counted.no_room)).waitFor();
    await part.scrollIntoViewIfNeeded();
  });
  console.log('4 when their part is used up they stand in MarkX, and "Operations" says how many');

  // The goods are on sale again, and no order stays open from this connection.
  for (const order of [second, third, fourth]) await cancels(order);
  nothingElseWentWrong(Array(refused).fill(['the staff', 401]));
  console.log('news by email: PASSED');
} finally {
  setting(120);
  setting(1, OPEN_ORDERS);
  // The demo shop is as before for the journeys that follow.
  if (shopPhone) python('db.execute(text("update users set email = null, email_confirmed_at = null, password_hash = null, password_changed_at = null, language = \'en\' where phone = :p"), {"p": sys.argv[1]})', `+251${shopPhone.slice(1)}`);
  mail.stop();
  await browser.close();
}
