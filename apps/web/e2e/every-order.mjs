// I see every order (D-165), in a real browser against a running API (8000) and web app (3000)
// filled by scripts/seed_demo.py (DEMO data):
//
//   MARKX_DEMO_TOTP_SECRET=SECRET node e2e/every-order.mjs [screenshot-folder]
//
// 1. Five buyers order; the founder, on a phone, opens "Orders desk": the order stands under "All", the
//    newest first, and nothing about the buyer with it.
// 2. "Needs somebody" is open first: a shop that does not answer, a delivery that did not work, one
//    that is on its way for too long, one that was not sent for a day, one without a payment. Each says
//    why, and calls the shop with one press. "Today" has the same number and leads there.
// 3. The order opens with one tap and leads back; looking for a code stays.
// 4. What was put right goes from the list.
//
// English and Amharic, axe on every list, 320 pixels, letters twice as large. The journey lets time
// pass in the database. Names and numbers are made up.
import { spawnSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

import { accessible, BASE, birr, caller, expect, fits, letters, main, nothingElseWentWrong, PHONE, same, SHOPS, signIn, signInStaff, watch } from './phone.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const RUN = `${randomInt(1e5, 1e6)}`;
const COVER = 'iVBORw0KGgoAAAANSUhEUgAAAHgAAABaCAIAAAD8YgW4AAAA4UlEQVR4nO3QQRHAIADAMEDIdCIRWVOx8liioNf57DP43rod8BdGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjL6p6AhINcwbMAAAAAElFTkSuQmCC';
const STORE = 'bole-phone-house';
const words = Object.fromEntries(['en', 'am'].map((lang) => [lang, JSON.parse(readFileSync(new URL(`../messages/${lang}.json`, import.meta.url), 'utf8'))]));

function python(script, ...args) {
  const done = spawnSync('uv', ['run', 'python', '-c', `import sys
from datetime import UTC, datetime, timedelta
from sqlalchemy import create_engine, select, text, update
from markx.core.config import get_config
from markx.core.db import session_scope
from markx.orders.models import SellerOrder
now = datetime.now(UTC)
def part(code, **values):
    with session_scope() as db:
        db.execute(update(SellerOrder).where(SellerOrder.order_id == select(text("id")).select_from(text("orders")).where(text("code = :code")).params(code=code).scalar_subquery()).values(**values))
${script}`, ...args], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(done.status === 0, `the demo data: ${done.stderr.slice(-700)}`);
}

const browser = await chromium.launch();
try {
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
  const checked = async (page, label) => {
    await accessible(page, label);
    await page.setViewportSize({ width: 320, height: 640 });
    await fits(page, `${label}, 320 pixels`);
    await page.setViewportSize(PHONE.viewport);
    await letters(page, 2);
    await fits(page, `${label}, letters twice as large`);
    await letters(page, 1);
  };
  const shot = async (page, name, lang) => {
    if (!shots) return;
    for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
      await page.setViewportSize(size);
      await page.waitForTimeout(300);
      await page.screenshot({ path: `${shots}/every-order-${name}-${device}-${lang}.png`, fullPage: true });
    }
  };

  // 0. Five orders, each of a buyer of its own, and the shop does its steps.
  const shop = await open('the shop');
  await shop.goto(`${BASE}/en/sign-in?next=/en/cart`);
  await signIn(shop, SHOPS[STORE]);
  await shop.waitForURL(`${BASE}/en/cart`);
  const asShop = caller(shop);
  const sellerId = (await asShop('GET', '/api/v1/me')).body.sellers.find((one) => one.store_slug === STORE).seller_id;
  const listing = await shop.evaluate(async ([id, run, cover]) => {
    const csrf = decodeURIComponent((document.cookie.split('; ').find((c) => c.startsWith('markx_csrf=')) || '=').split('=')[1]);
    const categories = await (await fetch('/api/v1/catalog/categories?lang=en')).json();
    const all = (list) => list.flatMap((one) => [one, ...all(one.children ?? [])]);
    const form = new FormData();
    form.append('listing', JSON.stringify({
      category_id: all(categories).at(-1).id, title_en: `Reading lamp ${run} (DEMO)`, title_am: `የንባብ መብራት ${run} (DEMO)`, description_en: 'A made-up lamp for the demo.', condition: 'new', handmade: false,
      price_santim: 85000, quantity: 9, delivers_by_seller_rider: true, offers_shop_collection: false, accepts_banned_list: true,
    }));
    form.append('photos', new Blob([Uint8Array.from(atob(cover), (c) => c.charCodeAt(0))], { type: 'image/png' }), 'cover.png');
    const answer = await fetch(`/api/v1/seller/${id}/listings?lang=en`, { method: 'POST', body: form, headers: { 'X-MarkX-Client': 'web', 'X-CSRF-Token': csrf } });
    return { status: answer.status, body: await answer.json() };
  }, [sellerId, RUN, COVER]);
  expect(listing.status === 201, `the listing: ${listing.status} ${JSON.stringify(listing.body)}`);
  const worker = spawnSync('uv', ['run', 'python', '-m', 'markx.worker', '--once'], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(worker.status === 0, `the worker pass failed: ${worker.stderr.slice(-400)}`);
  const zones = await done(asShop('GET', '/api/v1/delivery/zones'), 'the areas');
  const area = zones.flatMap((zone) => zone.areas ?? []).find((one) => one.name_en === 'Bole Medhanialem');
  const orders = [];
  for (let at = 0; at < 5; at += 1) {
    const buyer = await open('a buyer');
    await buyer.goto(`${BASE}/en/cart`);
    const asks = caller(buyer);
    const phone = `0900${RUN.slice(0, 5)}${at}`;
    await done(asks('POST', '/api/v1/auth/otp/request', { phone, language: 'en' }), 'the code');
    const code = (await asks('GET', `/api/v1/dev/sms-inbox?phone=${phone}`)).body.at(-1).text.match(/\b\d{6}\b/)[0];
    await done(asks('POST', '/api/v1/auth/otp/verify', { phone, code }), 'signing in');
    await done(asks('PUT', `/api/v1/cart/items/${listing.body.offer_id}`, { quantity: 1 }), 'the cart');
    const address = await done(asks('POST', '/api/v1/me/addresses', { recipient_name: `Demo Buyer ${at}`, phone, delivery_area_id: area.id, landmark: 'Behind the demo mall, the green gate' }), 'the address');
    const deliveries = [{ store_slug: STORE, method: 'seller_rider' }];
    const quote = await done(asks('POST', '/api/v1/checkout/quote?lang=en', { address_id: address.id, deliveries }), 'the quote');
    const order = await done(asks('POST', '/api/v1/checkout?lang=en', { address_id: address.id, deliveries, payment_method: 'cash', expected_total_santim: quote.grand_total_santim, idempotency_key: `journey-desk-${RUN}-${at}-of-five` }), 'the order');
    const part = order.seller_orders[0].id;
    orders.push({ code: order.code, total: quote.grand_total_santim, part });
    const steps = [[], ['confirm', 'ready', 'dispatch', 'delivery-failed'], ['confirm', 'ready', 'dispatch'], ['confirm'], ['confirm', 'ready', 'dispatch', 'handover']][at];
    for (const step of steps) {
      let body = step === 'delivery-failed' ? { reason: 'Demo: nobody opened.' } : {};
      if (step === 'handover') body = { code: (await done(asks('GET', `/api/v1/me/orders/${order.id}`), 'the order')).seller_orders[0].handover_code };
      await done(asShop('POST', `/api/v1/seller/${sellerId}/orders/${part}/${step}`, body), step);
    }
    await buyer.context().close();
  }
  const [silent, failed, road, unsent, unpaid] = orders;

  // 1. The founder's phone.
  const founder = await open('the founder');
  const refused = await signInStaff(founder, process.env.MARKX_DEMO_TOTP_SECRET);
  const asFounder = caller(founder);
  const cards = () => main(founder).locator('[data-order]').evaluateAll((all) => all.map((one) => [one.dataset.order, one.dataset.reason ?? '', one.innerText, one.querySelector('a[href^="tel:"]')?.getAttribute('href') ?? '']));
  for (const lang of ['am', 'en']) {
    const w = words[lang].desk;
    await founder.goto(`${BASE}/${lang}/admin/orders`, { waitUntil: 'networkidle' });
    await main(founder).getByRole('link', { name: w.all, exact: true }).tap();
    await main(founder).locator('[data-orders=all]').waitFor();
    const all = await cards();
    expect(same(all.slice(0, 5).map(([code]) => code), [...orders].reverse().map(({ code }) => code)), `the newest first: ${all.slice(0, 5).map(([code]) => code)}`);
    expect(all[4][2].includes(w.piece) && all[4][2].includes(birr(silent.total).replace('ETB ', '')), `the pieces and the amount: ${all[4][2]}`);
    const text = await main(founder).innerText();
    for (const never of ['Demo Buyer', RUN.slice(0, 5), 'green gate', 'Medhanialem', 'መድኃኔዓለም']) expect(!text.includes(never), `the list says “${never}”`);
    await checked(founder, `every order (${lang})`);
    await shot(founder, 'all', lang);
  }
  console.log(`1 five orders stand in the list, the newest first, and nobody's name, number or place`);

  // 2. Time passes.
  python(`part(sys.argv[1], response_deadline=now + timedelta(minutes=9))
part(sys.argv[3], confirmed_at=now - timedelta(hours=26))
part(sys.argv[4], delivered_at=now - timedelta(hours=30))
engine = create_engine(get_config().migration_database_url)
with engine.begin() as db:
    db.execute(text("alter table order_status_events disable trigger user"))
    db.execute(text("update order_status_events set occurred_at = occurred_at - interval '3 days' where seller_order_id = cast(:part as uuid)"), {"part": sys.argv[2]})
    db.execute(text("alter table order_status_events enable trigger user"))`, silent.code, road.part, unsent.code, unpaid.code);
  const shopPhone = `tel:+251${SHOPS[STORE].slice(1)}`;
  for (const lang of ['am', 'en']) {
    const w = words[lang].desk;
    await founder.goto(`${BASE}/${lang}/admin`, { waitUntil: 'networkidle' });
    const count = (await done(asFounder('GET', '/api/v1/admin/today'), 'today')).waiting.find((one) => one.key === 'orders').count;
    await shot(founder, 'today', lang);
    await main(founder).getByRole('link', { name: words[lang].today.list_orders }).tap();
    await main(founder).locator('[data-orders=needs]').waitFor();
    const need = await cards();
    expect(need.length === count, `"Today" says ${count}, the list has ${need.length}`);
    const ours = need.filter(([code]) => orders.some((one) => one.code === code));
    expect(same(ours.map(([code, reason]) => [code, reason]), [[silent.code, 'unanswered'], [failed.code, 'failed'], [road.code, 'on_the_road'], [unsent.code, 'not_sent'], [unpaid.code, 'not_paid']]), `what needs somebody: ${JSON.stringify(ours.map(([code, reason]) => [code, reason]))}`);
    for (const [code, reason, text, phone] of ours) {
      expect(text.includes(w[`reason_${reason}`].split('{')[0].trim().split(' ')[0]) && !text.includes('{'), `${code} does not say why: ${text}`);
      expect(phone === shopPhone, `the button calls ${phone}`);
    }
    const [box] = await main(founder).locator('[data-order] a[href^="tel:"]').evaluateAll((all) => all.map((one) => one.getBoundingClientRect().height));
    expect(box >= 48, 'the button to call is too small');
    await checked(founder, `what needs somebody (${lang})`);
    await shot(founder, 'needs', lang);
    await main(founder).getByRole('link', { name: w.on_the_way, exact: true }).tap();
    await main(founder).locator('[data-orders=on_the_way]').waitFor();
    expect((await cards()).some(([code]) => code === road.code) && !(await cards()).some(([code]) => code === unsent.code), 'what is on its way');
    await checked(founder, `on its way (${lang})`);
    await shot(founder, 'on-the-way', lang);
  }
  console.log('2 what needs somebody stands first, the most urgent on top, each with why and a button to call the shop');

  // 3. One order, and back; a code.
  await founder.goto(`${BASE}/en/admin/orders`, { waitUntil: 'networkidle' });
  await main(founder).getByRole('link', { name: failed.code, exact: true }).tap();
  await main(founder).getByText('Demo: nobody opened.').first().waitFor({ state: 'attached' });
  await checked(founder, 'one order, from the list');
  await main(founder).getByRole('link', { name: words.en.desk.back }).tap();
  await main(founder).locator('[data-orders=needs]').waitFor();
  await main(founder).locator('input[name=code]').fill(unpaid.code.toLowerCase());
  await main(founder).getByRole('button', { name: words.en.admin.find }).tap();
  await main(founder).getByRole('heading', { name: /./ }).nth(1).waitFor();
  expect((await main(founder).innerText()).includes(unpaid.code) && await main(founder).locator('[data-orders]').count() === 0, 'a code does not lead to its order alone');
  console.log('3 an order is one tap away, and its code finds it as before');

  // 4. Put right.
  for (const [one, step, body] of [[unpaid, 'payment', { method: 'cash' }], [failed, 'return', { reason: 'Demo: the end of the journey.' }], [silent, 'decline', { reason: 'Demo: the end of the journey.' }], [unsent, 'ready', {}], [unsent, 'dispatch', {}], [unsent, 'delivery-failed', { reason: 'Demo.' }], [unsent, 'return', { reason: 'Demo.' }], [road, 'delivery-failed', { reason: 'Demo.' }], [road, 'return', { reason: 'Demo.' }]]) {
    await done(asShop('POST', `/api/v1/seller/${sellerId}/orders/${one.part}/${step}`, body), step);
  }
  await founder.goto(`${BASE}/en/admin/orders`, { waitUntil: 'networkidle' });
  expect(!(await cards()).some(([code]) => orders.some((one) => one.code === code)), 'what was put right still needs somebody');
  console.log('4 what was put right goes from the list');
  nothingElseWentWrong(Array(refused).fill(['the founder', 401]));
} finally {
  await browser.close();
}
console.log('every order: PASSED');
