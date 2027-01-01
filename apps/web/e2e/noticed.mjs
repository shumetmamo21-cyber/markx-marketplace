// Small things that people would notice (D-206), on a 360-pixel phone in a real browser against a running
// API (8000) and web app (3000) filled by scripts/seed_demo.py (DEMO data):
//
//   MARKX_DEMO_TOTP_SECRET=SECRET node e2e/noticed.mjs [screenshot-folder]
//
// 1. Staff: "Today" says what MarkX earns; an order is found without its two letters; "Days of rest" is
//    found in the settings.
// 2. A shop reads when its first bill comes, and in its list of orders that the buyer says: paid.
// 3. A guest whose order is not there any more reads what to do.
import { execFileSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { createRequire } from 'node:module';

import { messages } from './name.mjs';
import { accessible, BASE, caller, expect, fits, main, nothingElseWentWrong, PHONE, SHOPS, signIn, signInStaff, watch } from './phone.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const WORDS = { en: messages('en'), am: messages('am') };
const { en } = WORDS;
const SHOP = 'piassa-electronics';
const RUN = randomInt(1e5, 1e6);
const COVER = 'iVBORw0KGgoAAAANSUhEUgAAAHgAAABaCAIAAAD8YgW4AAAA4UlEQVR4nO3QQRHAIADAMEDIdCIRWVOx8liioNf57DP43rod8BdGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjL6p6AhINcwbMAAAAAElFTkSuQmCC';
/** One page in both languages: looked at, and its picture on a phone and on a computer. */
const looked = async (page, path, name, says) => {
  for (const lang of ['am', 'en']) {
    await page.goto(`${BASE}/${lang}${path}`, { waitUntil: 'networkidle' });
    for (const words of says(WORDS[lang])) expect((await main(page).innerText()).includes(words), `${name} (${lang}) does not say: ${words}`);
    await accessible(page, `${name} (${lang})`);
    await fits(page, `${name} (${lang})`);
    if (!shots) continue;
    await page.screenshot({ path: `${shots}/noticed-${name}-phone-${lang}.png`, fullPage: true });
    await page.setViewportSize({ width: 1024, height: 768 });
    await page.waitForTimeout(200);
    await page.screenshot({ path: `${shots}/noticed-${name}-desktop-${lang}.png`, fullPage: true });
    await page.setViewportSize(PHONE.viewport);
  }
};
const done = async (answer, what) => {
  const { status, body } = await answer;
  expect(status >= 200 && status < 300, `${what}: ${status} ${JSON.stringify(body)}`);
  return body;
};

const browser = await chromium.launch();
const phone = async (who) => {
  const page = await (await browser.newContext(PHONE)).newPage();
  page.setDefaultTimeout(15_000);
  watch(page, who);
  return page;
};

try {
  // A shop sells a key, and its buyer says that it is paid.
  const shop = await phone('shop');
  await shop.goto(`${BASE}/en/sign-in?next=/en/seller`);
  await signIn(shop, SHOPS[SHOP]);
  await shop.waitForURL((url) => !url.pathname.endsWith('/sign-in'));
  const asShop = caller(shop);
  const seller = (await asShop('GET', '/api/v1/me')).body.sellers.find((one) => one.store_slug === SHOP).seller_id;
  await done(asShop('PUT', `/api/v1/seller/${seller}/buyer-payment-account`, { kind: 'telebirr', account_name: 'Piassa Electronics (DEMO)', account_number: '0911 000 998' }), 'where buyers pay');
  const listing = await shop.evaluate(async ([id, run, cover]) => {
    const csrf = decodeURIComponent((document.cookie.split('; ').find((c) => c.startsWith('markx_csrf=')) || '=').split('=')[1]);
    const categories = await (await fetch('/api/v1/catalog/categories?lang=en')).json();
    const all = (list) => list.flatMap((one) => [one, ...all(one.children ?? [])]);
    const form = new FormData();
    form.append('listing', JSON.stringify({
      category_id: all(categories).at(-1).id, title_en: `Course key ${run} (DEMO)`, description_en: 'A made-up licence key for the demo.', condition: 'new', handmade: false,
      price_santim: 15000, quantity: 0, digital_delivery: 'key', delivers_by_seller_rider: false, offers_shop_collection: false, accepts_banned_list: true,
    }));
    form.append('photos', new Blob([Uint8Array.from(atob(cover), (c) => c.charCodeAt(0))], { type: 'image/png' }), 'cover.png');
    const answer = await fetch(`/api/v1/seller/${id}/listings?lang=en`, { method: 'POST', body: form, headers: { 'X-MarkX-Client': 'web', 'X-CSRF-Token': csrf } });
    return { status: answer.status, body: await answer.json() };
  }, [seller, RUN, COVER]);
  expect(listing.status === 201, `the listing: ${listing.status} ${JSON.stringify(listing.body)}`);
  // Its picture is made by the worker, and only then it is for sale.
  execFileSync('uv', ['run', 'python', '-c', 'from markx.worker import runner; runner.main(["--once"]); runner.main(["--once"])'], { cwd: new URL('../../api/', import.meta.url), stdio: 'ignore' });
  const buyer = await phone('buyer');
  await buyer.goto(`${BASE}/en`, { waitUntil: 'networkidle' });
  const asBuyer = caller(buyer);
  await done(asBuyer('POST', '/api/v1/auth/email/register', { name: 'Hirut Tadesse (DEMO)', email: `hirut${RUN}@example.com`, password: 'journey-only-password-1', language: 'en' }), 'registering');
  await done(asBuyer('PUT', `/api/v1/cart/items/${listing.body.offer_id}`, { quantity: 1 }), 'the cart');
  const quote = await done(asBuyer('POST', '/api/v1/checkout/quote', { deliveries: [] }), 'the quote');
  const order = await done(asBuyer('POST', '/api/v1/checkout', { deliveries: [], payment_method: 'telebirr', expected_total_santim: quote.grand_total_santim, idempotency_key: `noticed-journey-${RUN}` }), 'the order');
  const part = order.seller_orders[0].id;
  await done(asShop('POST', `/api/v1/seller/${seller}/orders/${part}/confirm`, {}), 'accepting it');
  await shop.goto(`${BASE}/en/seller/${seller}/orders?tab=confirmed`, { waitUntil: 'networkidle' });
  const row = main(shop).locator('li').filter({ hasText: order.code });
  await row.waitFor();
  expect(await row.locator('[data-says-paid]').count() === 0, 'the list says paid before the buyer did');
  await done(asBuyer('POST', `/api/v1/me/orders/${order.id}/seller-orders/${part}/paid?lang=en`, { method: 'telebirr', reference: `NT${RUN}X` }), '"I have paid"');

  // 1. Staff.
  const staff = await phone('staff');
  // A code that an earlier sign-in used is refused, and the next one is typed.
  const refusals = await signInStaff(staff, process.env.MARKX_DEMO_TOTP_SECRET);
  await looked(staff, '/admin', 'today', (t) => [t.today.earnings, t.today.earn_fee, t.today.earn_note]);
  expect(await staff.locator('[data-earnings] h3').count() === 2, 'not this month and the last one');
  await staff.goto(`${BASE}/en/admin/orders`, { waitUntil: 'networkidle' });
  await main(staff).locator('input[name=code]').fill(order.code.slice(3).toLowerCase());
  await main(staff).locator('input[name=code]').press('Enter');
  await main(staff).getByText(order.code).first().waitFor();
  for (const [lang, typed] of [['en', 'Days of rest'], ['am', WORDS.am.restDays.title]]) {
    await staff.goto(`${BASE}/${lang}/admin/settings`, { waitUntil: 'networkidle' });
    await main(staff).locator('[data-find-setting]').fill(typed);
    await main(staff).getByRole('heading', { name: WORDS[lang].restDays.title }).waitFor();
    await main(staff).locator('[data-find-setting]').fill('nothing of that kind');
    await main(staff).getByRole('heading', { name: WORDS[lang].restDays.title }).waitFor({ state: 'hidden' });
  }
  console.log('1 staff: what MarkX earns, an order without its two letters, and the days of rest');

  // 2. The shop.
  await looked(shop, `/seller/${seller}/orders?tab=confirmed`, 'orders', (t) => [t.seller.buyerSaysPaid]);
  await looked(shop, `/seller/${seller}/bills`, 'bills', (t) => [t.seller.billsTitle]);
  const bills = await main(shop).innerText();
  const first = [en.seller.billsNone, en.seller.billsNoneFree.split('{')[0]].some((words) => bills.includes(words.trim()));
  expect(first || await main(shop).locator('li').count() > 0, 'a shop without a bill does not read when the first one comes');
  console.log('2 a shop: when the first bill comes, and that the buyer says: paid');

  // 3. A guest.
  const guest = await phone('guest');
  await looked(guest, `/track/${order.id}?expires=1&signature=${'x'.repeat(43)}`, 'order-gone', (t) => [t.errors.orderGone, t.errors.orderGoneLead, t.lostOrder.title]);
  await main(guest).getByRole('link', { name: en.lostOrder.title }).tap();
  await guest.waitForURL((url) => url.pathname === '/en/lost-order');
  console.log('3 a guest whose order is not there any more is led to the open ones');

  nothingElseWentWrong([['guest', 404], ['guest', 404], ...Array(refusals).fill(['staff', 401])]);
  console.log('noticed ok');
} finally {
  await browser.close();
}
