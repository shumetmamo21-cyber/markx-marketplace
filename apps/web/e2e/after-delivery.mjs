// What happens after an order that the shop says did not arrive, and answers to
// people who ask about their data (D-134), on a 360-pixel phone with a touch
// screen, in a real browser against a running API (8000) and web app (3000)
// filled by scripts/seed_demo.py (DEMO data; the fake SMS sender):
//
//   MARKX_DEMO_TOTP_SECRET=… node e2e/after-delivery.mjs [screenshot-folder]
//
// 1. A guest and a member order; the shop marks both deliveries as failed. Both
//    are asked "Did you get this order?" on their own page: the member says no,
//    and corrects nothing; the guest says yes on the order's own link.
// 2. The shop reads what the guest says. Staff find the order in their list,
//    write to both sides, and both answer; nobody can write before staff do.
// 3. Staff decide that it was delivered. The guest, the shop and the desk read
//    it with the reason, and the shop reads that the fee is charged.
// 4. Staff see how many accepted orders of each shop ended without a sale.
// 5. Somebody asks for a copy of their data; staff answer and close it; the
//    person reads the answer on their account page.
//
// English and Amharic, axe on every new part of a page, on the phone and on a
// desktop screen.
import { spawnSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

import { accessible, BASE, caller, expect, main, nothingElseWentWrong, PHONE, SHOPS, signIn, watch } from './phone.mjs';
import { unusedCode } from './staff-code.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const TOTP = process.env.MARKX_DEMO_TOTP_SECRET;
expect(TOTP, 'set MARKX_DEMO_TOTP_SECRET to the demo staff secret the seed printed');
const RUN = `${randomInt(1e5, 1e6)}`;
const words = Object.fromEntries(['en', 'am'].map((lang) => [lang, JSON.parse(readFileSync(new URL(`../messages/${lang}.json`, import.meta.url), 'utf8'))]));
const w = words.en.received;
const COVER = 'iVBORw0KGgoAAAANSUhEUgAAAHgAAABaCAIAAAD8YgW4AAAA4UlEQVR4nO3QQRHAIADAMEDIdCIRWVOx8liioNf57DP43rod8BdGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjL6p6AhINcwbMAAAAAElFTkSuQmCC';
const button = (part, name) => part.getByRole('button', { name, exact: true });
const SIZES = [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]];

const browser = await chromium.launch();
try {
  const open = async (who) => {
    const page = await (await browser.newContext({ ...PHONE, ...(shots ? { deviceScaleFactor: 2 } : {}) })).newPage();
    watch(page, who);
    return page;
  };
  const signedIn = async (who, phone) => {
    const page = await open(who);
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
  /** The page in both languages, checked, and `part` of it kept at both sizes. */
  const both = async (page, path, part, label, name) => {
    for (const lang of ['am', 'en']) {
      await page.goto(`${BASE}/${lang}${path}`, { waitUntil: 'networkidle' });
      await part(page, lang).first().waitFor();
      for (const [device, size] of SIZES) {
        await page.setViewportSize(size);
        await accessible(page, `${label} (${lang}, ${device})`);
        if (!shots) continue;
        await part(page, lang).first().evaluate((element) => element.scrollIntoView({ block: 'center' }));
        await page.waitForTimeout(150);
        await page.screenshot({ path: `${shots}/${name}-${device}-${lang}.png` });
      }
    }
  };
  const asked = (page) => main(page).locator('[data-received]');

  // 0. A shop with five of something to bring, and two orders for it.
  const shop = await signedIn('the shop', SHOPS['bole-phone-house']);
  const asShop = caller(shop);
  const sellerId = (await asShop('GET', '/api/v1/me')).body.sellers.find((one) => one.store_slug === 'bole-phone-house').seller_id;
  const listing = await shop.evaluate(async ([id, run, cover]) => {
    const csrf = decodeURIComponent((document.cookie.split('; ').find((c) => c.startsWith('markx_csrf=')) || '=').split('=')[1]);
    const categories = await (await fetch('/api/v1/catalog/categories?lang=en')).json();
    const all = (list) => list.flatMap((one) => [one, ...all(one.children ?? [])]);
    const form = new FormData();
    form.append('listing', JSON.stringify({
      category_id: all(categories).at(-1).id, title_en: `Phone stand ${run} (DEMO)`, description_en: 'A made-up phone stand for the demo.', condition: 'new', handmade: false,
      price_santim: 45000, quantity: 5, delivers_by_seller_rider: true, offers_shop_collection: false, accepts_banned_list: true,
    }));
    form.append('photos', new Blob([Uint8Array.from(atob(cover), (c) => c.charCodeAt(0))], { type: 'image/png' }), 'cover.png');
    const answer = await fetch(`/api/v1/seller/${id}/listings?lang=en`, { method: 'POST', body: form, headers: { 'X-MarkX-Client': 'web', 'X-CSRF-Token': csrf } });
    return { status: answer.status, body: await answer.json() };
  }, [sellerId, RUN, COVER]);
  expect(listing.status === 201, `the listing: ${listing.status} ${JSON.stringify(listing.body)}`);
  const worker = spawnSync('uv', ['run', 'python', '-m', 'markx.worker', '--once'], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(worker.status === 0, `the worker pass failed: ${worker.stderr.slice(-400)}`);

  const guest = await open('the guest');
  await guest.goto(`${BASE}/en/cart`);
  const asGuest = caller(guest);
  const buyer = await signedIn('the buyer', `0916${String(randomInt(0, 1e6)).padStart(6, '0')}`);
  const asBuyer = caller(buyer);
  const zones = await done(asGuest('GET', '/api/v1/delivery/zones'), 'the areas');
  const area = zones.flatMap((zone) => zone.areas ?? []).find((one) => one.name_en === 'Bole Medhanialem') ?? zones.flatMap((zone) => zone.areas ?? [])[0];
  const who = { recipient_name: 'Demo Guest', phone: `0911${String(randomInt(0, 1e6)).padStart(6, '0')}`, delivery_area_id: area.id, landmark: 'Demo building, second floor' };
  const deliveries = [{ store_slug: 'bole-phone-house', method: 'seller_rider' }];
  await done(asGuest('PUT', `/api/v1/cart/items/${listing.body.offer_id}`, { quantity: 1 }), 'the guest\'s cart');
  const guestQuote = await done(asGuest('POST', '/api/v1/checkout/guest/quote?lang=en', { guest: who, deliveries }), 'the guest\'s quote');
  const guestOrder = await done(asGuest('POST', '/api/v1/checkout/guest?lang=en', { guest: who, deliveries, payment_method: 'cash', expected_total_santim: guestQuote.grand_total_santim, idempotency_key: `journey-after-guest-${RUN}` }), 'the guest\'s order');
  const link = guestOrder.tracking_path.replace('/api/v1/track/', '/track/');
  const address = await done(asBuyer('POST', '/api/v1/me/addresses', { ...who, recipient_name: 'Demo Buyer' }), 'the address');
  await done(asBuyer('PUT', `/api/v1/cart/items/${listing.body.offer_id}`, { quantity: 1 }), 'the cart');
  const quote = await done(asBuyer('POST', '/api/v1/checkout/quote?lang=en', { address_id: address.id, deliveries }), 'the quote');
  const order = await done(asBuyer('POST', '/api/v1/checkout', { address_id: address.id, deliveries, payment_method: 'cash', expected_total_santim: quote.grand_total_santim, idempotency_key: `journey-after-buyer-${RUN}` }), 'the order');
  const ours = (await done(asShop('GET', `/api/v1/seller/${sellerId}/orders`), 'the shop\'s orders'));
  const part = (code) => ours.find((one) => one.order_code === code).id;
  for (const code of [guestOrder.order_code, order.code]) {
    const base = `/api/v1/seller/${sellerId}/orders/${part(code)}`;
    for (const [step, body] of [['confirm', {}], ['ready', {}], ['dispatch', {}], ['delivery-failed', { reason: 'Demo: nobody opened the door.' }]]) await done(asShop('POST', `${base}/${step}`, body), step);
  }
  const theirs = `/seller/${sellerId}/orders/${part(guestOrder.order_code)}`;

  // 1. Both are asked, each on their own page.
  await both(guest, link, asked, 'did you get it, on a guest\'s link', 'received-guest');
  await both(buyer, `/orders/${order.id}`, asked, 'did you get it', 'received-buyer');
  await button(asked(buyer), w.no).tap();
  await main(buyer).getByRole('status').getByText(w.thanks).waitFor();
  await asked(buyer).getByText(w.saidNo).waitFor();
  expect(await button(asked(buyer), w.no).count() === 0 && await button(asked(buyer), w.yes).count() === 1, 'the answer cannot be corrected');
  await main(shop).page().goto(`${BASE}/en/seller/${sellerId}/orders/${part(order.code)}`, { waitUntil: 'networkidle' });
  expect(await main(shop).locator('[data-shop-received]').count() === 0, 'the shop is told about a buyer who says the same');
  await button(asked(guest), w.yes).tap();
  await main(guest).getByRole('status').getByText(w.thanks).waitFor();
  await asked(guest).getByText(w.staffLook).waitFor();
  expect(await guest.locator('main textarea').count() === 0, 'the guest can write before staff have asked');
  await both(guest, link, asked, 'the guest said yes', 'received-said-yes');
  console.log(`1 ${guestOrder.order_code} and ${order.code}: both buyers are asked whether they got it; one says no, the guest says yes`);

  // 2. The shop, and staff who ask both.
  const said = (page) => main(page).locator('[data-shop-received]');
  await both(shop, theirs, said, 'the shop reads that the buyer got it', 'received-shop');
  const staff = await (await browser.newContext({ viewport: { width: 1280, height: 900 }, ...(shots ? { deviceScaleFactor: 2 } : {}) })).newPage();
  watch(staff, 'staff');
  await staff.goto(`${BASE}/en/admin/sign-in`);
  await staff.fill('input[name=phone]', '0911000900');
  await staff.fill('input[name=password]', process.env.MARKX_DEMO_STAFF_PASSWORD || 'demo-only-staff-password-1');
  // A code opens one session; another journey may have used this half minute's.
  let refusals = 0;
  for (; refusals < 3; refusals += 1) {
    await staff.fill('input[name=totp]', await unusedCode(TOTP));
    await staff.getByRole('button', { name: 'Sign in' }).click();
    if ((await Promise.race([staff.waitForURL(/\/en\/admin(?!\/sign-in)/).then(() => 'in'), staff.locator('form [role=alert]').waitFor().then(() => 'refused')])) === 'in') break;
    await staff.waitForTimeout(30_000 - (Date.now() % 30_000) + 1_000);
  }
  await both(staff, '/admin/problems', (page) => page.locator('li', { hasText: guestOrder.order_code }), 'the list of problems', 'received-staff-list');
  const desk = `/admin/orders?code=${guestOrder.order_code}`;
  const sees = (page) => page.locator('[data-staff-received]');
  await both(staff, desk, sees, 'an order both sides disagree on', 'received-staff');
  await sees(staff).locator('textarea[name=body]').fill('Demo: when was it brought, and who took it?');
  await button(sees(staff), words.en.admin.askBothSend).click();
  await sees(staff).getByText('MarkX staff: Demo: when was it brought').or(sees(staff).getByText('Demo: when was it brought, and who took it?')).first().waitFor();
  await guest.goto(`${BASE}/en${link}`, { waitUntil: 'networkidle' });
  await asked(guest).getByLabel(w.talkLabel).fill('Demo: on Monday, my brother took it.');
  await button(asked(guest), w.talkSend).tap();
  await main(guest).getByText(w.talkSent).waitFor();
  await shop.goto(`${BASE}/en${theirs}`, { waitUntil: 'networkidle' });
  await said(shop).getByText('Demo: on Monday, my brother took it.').waitFor();
  await said(shop).getByLabel(w.talkLabel).fill('Demo: true, our rider marked the wrong order.');
  await button(said(shop), w.talkSend).tap();
  await main(shop).getByText(w.talkSent).waitFor();
  await both(guest, link, asked, 'the messages, for the guest', 'received-talk');
  console.log('2 the shop reads it; staff ask both, and both answer on their own page');

  // 3. The decision.
  await both(staff, desk, sees, 'the answers, for staff', 'received-staff-answers');
  await staff.goto(`${BASE}/en${desk}`, { waitUntil: 'networkidle' });
  await sees(staff).getByLabel(words.en.admin.wasDeliveredYes).check();
  await sees(staff).getByLabel(words.en.admin.wasDeliveredReason).fill('Demo: both say that it was brought on Monday.');
  await button(sees(staff), words.en.admin.decide).click();
  await sees(staff).getByText(w.decidedYes, { exact: false }).waitFor();
  expect(await sees(staff).locator('textarea').count() === 0, 'staff can still write or decide');
  await both(guest, link, (page, lang) => main(page).getByText(words[lang].received.decidedYes), 'the decision, for the guest', 'received-decided-guest');
  await both(shop, theirs, (page, lang) => main(page).getByText(words[lang].received.shopCharged), 'the decision, for the shop', 'received-decided-shop');
  const after = await done(asShop('GET', `/api/v1${theirs}?lang=en`), 'the order');
  // Still open: delivered on the usual way, with the buyer's time to report a problem.
  expect(after.status === 'delivered', `after the decision the order is ${after.status}`);
  console.log('3 staff decided that it was delivered: all three read it with the reason, and it goes on as every delivered order');

  // 4. Accepted orders that ended without a sale.
  await done(asShop('POST', `/api/v1/seller/${sellerId}/orders/${part(order.code)}/return`, { reason: 'Demo: nobody was at home.' }), 'taking the other one back');
  await both(staff, '/admin/without-sale', (page) => page.locator('[data-all-shops]'), 'orders without a sale', 'without-sale');
  await staff.locator('li', { hasText: 'Bole Phone House' }).getByText('ended without a sale').waitFor();
  console.log('4 for each shop, how many accepted orders ended without a sale, beside all shops together');

  // 5. A question about somebody's data.
  await buyer.goto(`${BASE}/en/account?show=help`, { waitUntil: 'networkidle' });
  await main(buyer).locator('textarea[name=note]').fill(`Demo ${RUN}: please send me what you keep about me.`);
  await button(main(buyer), words.en.account.requestSend).tap();
  await main(buyer).getByText(words.en.account.requestSent).waitFor();
  const request = (page) => page.locator('li', { hasText: `Demo ${RUN}` });
  await both(staff, '/admin/data-requests', request, 'requests about data', 'data-requests');
  await staff.goto(`${BASE}/en/admin/data-requests`, { waitUntil: 'networkidle' });
  expect(await button(request(staff), words.en.admin.dataCloseDone).count() === 0, 'it can be closed without an answer');
  await request(staff).locator('textarea[name=body]').fill('Demo: we will read it to you on the phone tomorrow.');
  await button(request(staff), words.en.admin.dataAnswerSend).click();
  await button(request(staff), words.en.admin.dataCloseDone).waitFor();
  await both(staff, '/admin/data-requests', request, 'an answered request', 'data-requests-answered');
  await staff.goto(`${BASE}/en/admin/data-requests`, { waitUntil: 'networkidle' });
  await button(request(staff), words.en.admin.dataCloseDone).click();
  await request(staff).waitFor({ state: 'detached' });
  await both(staff, '/admin/data-requests?status=closed', request, 'closed requests', 'data-requests-closed');
  await both(buyer, '/account?show=help', (page, lang) => main(page).getByText(words[lang].account.requestAnswers), 'the answer about my data', 'data-answer');
  await main(buyer).getByText('Demo: we will read it to you on the phone tomorrow.').waitFor();
  console.log('5 somebody asked about their data; staff answered and closed it; the person reads the answer');

  nothingElseWentWrong(Array.from({ length: refusals }, () => ['staff', 401]));
  console.log('AFTER THE DELIVERY: ALL PASSED');
} finally {
  await browser.close();
}
