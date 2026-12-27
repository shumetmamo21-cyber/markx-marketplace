// Open, closed, away (D-171), in a real browser against a running API (8000) and web app (3000) filled
// by scripts/seed_demo.py (DEMO data):
//
//   MARKX_DEMO_TOTP_SECRET=SECRET node e2e/open-closed-away.mjs [screenshot-folder]
//
// 1. A shop on a phone says its hours: it is closed today, and open all day on the others.
// 2. A buyer reads that before ordering: on the product, in the cart, at the checkout, and then on the order.
// 3. The shop wants to go away: first it answers the order that waits. Then one press, until a day.
// 4. Its goods can be seen with that day, and not ordered; its own first page says that it is away.
// 5. The founder enters a day of rest in "Settings"; every shop is closed for it, but one that says that it is
//    open. The founder takes it back.
// 6. "We are back": buyers can order again, and one press confirms the prices.
//
// English and Amharic, axe on every page, 320 pixels, letters twice as large. At the end the shop is as before.
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';

import { accessible, BASE, caller, expect, fits, letters, main, nothingElseWentWrong, PHONE, SHOPS, signIn, signInStaff, watch } from './phone.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const STORE = 'bole-phone-house';
const PRODUCT = 'xiaomi-redmi-13c';
const words = Object.fromEntries(['en', 'am'].map((lang) => [lang, JSON.parse(readFileSync(new URL(`../messages/${lang}.json`, import.meta.url), 'utf8'))]));
const { opening: say, hours: own } = words.en;
/** The calendar day in Addis Ababa, so many days from now. */
const day = (ahead) => new Date(Date.now() + 3 * 3_600_000 + ahead * 86_400_000).toISOString().slice(0, 10);
const weekday = (new Date(`${day(0)}T12:00:00Z`).getUTCDay() + 6) % 7;
const ALL_DAY = { open: '00:00', close: '24:00' };

const browser = await chromium.launch();
try {
  const open = async (who) => {
    const page = await (await browser.newContext({ ...PHONE, ...(shots ? { deviceScaleFactor: 2 } : {}) })).newPage();
    watch(page, who);
    return page;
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
      await page.evaluate(async () => { for (let at = 0; at < document.body.scrollHeight; at += 400) { scrollTo(0, at); await new Promise((next) => { setTimeout(next, 60); }); } scrollTo(0, 0); });
      await page.waitForTimeout(300);
      await page.screenshot({ path: `${shots}/open-closed-away-${name}-${device}-${lang}.png`, fullPage: true });
    }
  };
  /** A page in both languages, checked and kept; `there` is what it must show. */
  const both = async (page, path, there, label, name) => {
    for (const lang of ['am', 'en']) {
      await page.goto(`${BASE}/${lang}${path}`);
      await there(page, words[lang]).first().waitFor();
      await checked(page, `${label}, ${lang}`);
      await shot(page, name, lang);
    }
  };

  // 1. The shop's hours, on its phone.
  const shop = await open('the shop');
  await shop.goto(`${BASE}/en/sign-in?next=/en/account`);
  await signIn(shop, SHOPS[STORE]);
  await shop.waitForURL((url) => url.pathname === '/en/account');
  const askShop = caller(shop);
  const mine = (await askShop('GET', '/api/v1/me')).body.sellers.find((one) => one.store_slug === STORE).seller_id;
  const base = `/seller/${mine}`;
  await askShop('PUT', `/api/v1${base}/hours`, { week: Array(7).fill(ALL_DAY) });
  await shop.goto(`${BASE}/en${base}`);
  await shop.goto(`${BASE}/en${base}/hours`);
  await shop.locator(`fieldset[data-day="${weekday}"] input[type=checkbox]`).first().uncheck();
  await main(shop).getByRole('button', { name: own.save }).tap();
  await main(shop).getByText(own.saved).waitFor();
  const kept = (await askShop('GET', `/api/v1${base}/hours`)).body;
  expect(kept.week[weekday] === null && kept.said, 'closed today, as the shop said');
  await both(shop, `${base}/hours`, (page, t) => main(page).getByRole('button', { name: t.hours.awayGo, exact: true }), "the shop's hours", 'hours');
  console.log('ok  a shop says its hours on its phone');

  // 2. What the buyer reads before ordering.
  const buyer = await open('the buyer');
  const closed = (page, t) => main(page).locator('[data-opening=closed]').filter({ hasText: t.opening.closed });
  await both(buyer, `/s/${STORE}`, closed, "the shop's page", 'shop');
  await buyer.goto(`${BASE}/en/sign-in?next=/en/account`);
  await signIn(buyer, `09115${String(Date.now()).slice(-5)}`);
  await buyer.waitForURL((url) => url.pathname === '/en/account');
  const ask = caller(buyer);
  const offers = (await ask('GET', `/api/v1/catalog/products/${PRODUCT}/offers`)).body.offers;
  const offer = offers.find((one) => one.store_slug === STORE);
  const product = `/p/${PRODUCT}?variant=${offer.variant_id}`;
  await both(buyer, product, closed, 'a product of a shop that is closed', 'product-closed');
  const area = (await ask('GET', '/api/v1/delivery/zones')).body.find((zone) => zone.areas.length).areas[0].id;
  const home = await ask('POST', '/api/v1/me/addresses', { recipient_name: 'Almaz (DEMO)', phone: '0911000950', delivery_area_id: area, landmark: 'The blue gate (DEMO)' });
  expect(home.status === 201, `an address: ${home.status} ${JSON.stringify(home.body)}`);
  expect((await ask('PUT', `/api/v1/cart/items/${offer.id}`, { quantity: 1 })).status === 200, 'it goes into the cart');
  await both(buyer, '/cart', closed, 'the cart', 'cart');
  for (const lang of ['am', 'en']) {
    await buyer.goto(`${BASE}/${lang}/checkout`);
    await main(buyer).getByRole('button', { name: words[lang].checkout.review }).tap();
    await closed(buyer, words[lang]).first().waitFor();
    await checked(buyer, `the last step of the checkout, ${lang}`);
    await shot(buyer, 'checkout', lang);
  }
  await main(buyer).getByRole('button', { name: new RegExp(`^${words.en.checkout.place}`) }).tap();
  await buyer.waitForURL(/\/en\/orders\/[0-9a-f-]{36}/);
  const order = new URL(buyer.url()).pathname.split('/').at(-1);
  await both(buyer, `/orders/${order}`, closed, 'the order while its shop is closed', 'order');
  const until = await main(buyer).locator('[data-opening=closed]').innerText();
  expect(/It opens tomorrow and answers then\./.test(until), `when it answers: ${until}`);
  console.log('ok  the product, the cart, the checkout and the order say when the shop answers');

  // 3. Away: first the order that waits.
  await both(shop, `${base}/hours`, (page, t) => main(page).getByText(t.hours.answerFirst), 'going away while an order waits', 'answer-first');
  const refused = await askShop('PUT', `/api/v1${base}/away`, { back_on: day(5) });
  expect(refused.body.error.code === 'orders_wait_for_answer', `away while an order waits: ${JSON.stringify(refused.body)}`);
  await main(shop).getByRole('link', { name: /MX-/ }).tap();
  await main(shop).getByRole('button', { name: words.en.seller.confirm }).tap();
  await main(shop).getByRole('button', { name: words.en.seller.markReady }).waitFor();
  await shop.goto(`${BASE}/en${base}/hours`);
  await main(shop).getByLabel(own.awayBack).fill(day(5));
  await main(shop).getByRole('button', { name: own.awayGo, exact: true }).tap();
  await main(shop).getByRole('button', { name: own.back }).first().waitFor();
  await both(shop, `${base}/hours`, (page, t) => main(page).getByRole('button', { name: t.hours.back }), 'a shop that is away', 'away');
  await both(shop, base, (page, t) => main(page).getByRole('button', { name: t.hours.back }), 'its first page while it is away', 'away-home');
  console.log('ok  a shop answers what waits, and is away with one press');

  // 4. Seen, and not ordered.
  const away = (page) => main(page).locator('[data-opening=away]');
  await both(buyer, product, away, 'a product of a shop that is away', 'product-away');
  const now = (await ask('GET', `/api/v1/catalog/products/${PRODUCT}/offers`)).body.offers.filter((one) => one.variant_id === offer.variant_id);
  expect(now.at(-1).store_slug === STORE && now.at(-1).takes_orders === false, 'it stands behind those that can be ordered');
  const card = main(buyer).locator('li').filter({ hasText: 'Bole Phone House' }).filter({ hasText: say.notNow });
  expect((await card.count()) === 1 && (await card.getByRole('button', { name: words.en.product.addToCart }).count()) === 0, 'nothing of it goes into a cart');
  expect((await ask('PUT', `/api/v1/cart/items/${offer.id}`, { quantity: 1 })).body.error.code === 'shop_takes_no_orders', 'the API refuses it too');
  await both(buyer, `/s/${STORE}`, away, 'the page of a shop that is away', 'shop-away');
  console.log('ok  the goods of a shop that is away can be seen, with the day, and not ordered');

  // 5. A day of rest for everybody.
  const staff = await (await browser.newContext({ viewport: { width: 1280, height: 900 } })).newPage();
  watch(staff, 'the founder');
  const refusals = await signInStaff(staff, process.env.MARKX_DEMO_TOTP_SECRET);
  await staff.goto(`${BASE}/en/admin/settings`);
  const rest = staff.locator('[data-rest-days]');
  const r = words.en.restDays;
  await rest.getByLabel(r.day, { exact: true }).fill(day(0));
  await rest.getByLabel(r.nameEn).fill('Christmas (DEMO)');
  await rest.getByLabel(r.nameAm).fill('ገና (DEMO)');
  await rest.getByRole('button', { name: r.add }).click();
  await rest.getByText('Christmas (DEMO)').waitFor();
  for (const lang of ['am', 'en']) {
    await staff.goto(`${BASE}/${lang}/admin/settings`);
    await staff.locator('[data-rest-days]').getByText('ገና (DEMO)').waitFor();
    await accessible(staff, `the days of rest in "Settings", ${lang}`);
    if (!shots) continue;
    for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
      await staff.setViewportSize(size);
      await staff.locator('[data-rest-days]').screenshot({ path: `${shots}/open-closed-away-rest-day-${device}-${lang}.png` });
    }
    await staff.setViewportSize({ width: 1280, height: 900 });
  }
  const resting = (page, t) => main(page).locator('[data-opening=closed]').filter({ hasText: t === words.en ? 'Christmas (DEMO)' : 'ገና (DEMO)' });
  await both(buyer, '/s/merkato-mobile', resting, 'a shop on a day of rest', 'shop-rest-day');
  await askShop('POST', `/api/v1${base}/back`);
  // As if nobody had said anything of this day: another run on the same data did.
  await askShop('PUT', `/api/v1${base}/rest-days/${day(0)}`, { is_open: false });
  await both(shop, `${base}/hours`, (page, t) => main(page).getByText(t.hours.restIsClosed), 'a day of rest, for the shop', 'shop-says-open');
  await main(shop).getByRole('button', { name: own.restOpen }).tap();
  await main(shop).getByText(own.restIsOpen).waitFor();
  await staff.locator('[data-rest-days]').getByRole('button', { name: r.remove }).click();
  await staff.locator('[data-rest-days]').getByText(r.none).waitFor();
  console.log('ok  the founder enters a day of rest, a shop says that it is open, and the day is taken back');

  // 6. Back, with one press, and its prices with another.
  expect((await askShop('PUT', `/api/v1${base}/away`, { back_on: day(3) })).status === 200, 'away once more');
  await shop.goto(`${BASE}/en${base}`);
  await main(shop).getByRole('button', { name: own.back }).tap();
  await main(shop).getByRole('button', { name: own.back }).waitFor({ state: 'detached' });
  await both(shop, `${base}/hours`, (page, t) => main(page).getByText(t.hours.confirmPrices), 'a shop that is back', 'back');
  await main(shop).getByRole('button', { name: words.en.seller.checkIn }).tap();
  await main(shop).getByRole('status').filter({ hasText: words.en.seller.checkedIn.split('{count}').at(-1).trim() }).waitFor();
  expect((await askShop('PUT', `/api/v1${base}/hours`, { week: Array(7).fill(ALL_DAY) })).status === 200, 'open every day again');
  // The piece goes back on the shelf, for the journeys that follow.
  const part = (await ask('GET', `/api/v1/me/orders/${order}`)).body.seller_orders[0].id;
  expect((await ask('POST', `/api/v1/me/orders/${order}/seller-orders/${part}/cancel`, {})).status === 200, 'the order is cancelled');
  await buyer.goto(`${BASE}/en${product}`);
  await main(buyer).locator('[data-opening=open]').first().waitFor();
  console.log('ok  "We are back": buyers can order again, and one press confirms the prices');

  nothingElseWentWrong([['the shop', 409], ['the buyer', 409], ...Array.from({ length: refusals }, () => ['the founder', 401])]);
} finally {
  await browser.close();
}
