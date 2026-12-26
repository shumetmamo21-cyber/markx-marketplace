// The rider gets a link for one delivery (S-15, D-161), in a real browser against a running
// API (8000) and web app (3000) filled by scripts/seed_demo.py (DEMO data):
//
//   MARKX_DEMO_TOTP_SECRET=SECRET node e2e/rider-link.mjs [screenshot-folder]
//   MARKX_BROWSER=chromium|webkit|firefox, MARKX_PHONE=small-and-slow: as main-journeys.mjs
//
// 1. A shop sends an order with its rider: the link stands first on the order's page, and one
//    press gives it to what the phone offers for sharing; Telegram, WhatsApp and SMS stand there
//    by name. The words that go with it name no buyer.
// 2. The rider, on a phone of 320 pixels without an account, sees what to take, whom to call,
//    where to bring it, the gate and what is to be paid. A wrong code counts, the same press sent
//    again after a lost answer does not; the right code is typed while the network breaks, and once
//    more: it is handed over once. Then nothing about the buyer stands there.
// 3. The buyer, the shop and staff read that the rider did it.
// 4. Another order, of a guest: it did not work. The shop hears of it and sends it again, with
//    a new link; it makes another and ends that one. Staff see the link and pass it on.
//
// English and Amharic, axe on every new page, 320 pixels, letters twice as large. In every
// picture the names, numbers and places are made up.
import { spawnSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

import { accessible, BASE, caller, connection, expect, fits, letters, main, nothingElseWentWrong, PHONE, SHOPS, signIn, signInStaff, watch, weigh, weightOf } from './phone.mjs';

const { chromium, webkit, firefox } = createRequire(import.meta.url)('playwright');
const engine = { chromium, webkit, firefox }[process.env.MARKX_BROWSER || 'chromium'];
// The rider's phone as in main-journeys.mjs (P-136-1): six times slower, on a slow network.
const SLOW = process.env.MARKX_PHONE === 'small-and-slow';
const shots = process.argv[2];
const RUN = `${randomInt(1e5, 1e6)}`;
const words = Object.fromEntries(['en', 'am'].map((lang) => [lang, JSON.parse(readFileSync(new URL(`../messages/${lang}.json`, import.meta.url), 'utf8'))]));
const { rider: r, riderLink: k, orders: o } = words.en;
const COVER = 'iVBORw0KGgoAAAANSUhEUgAAAHgAAABaCAIAAAD8YgW4AAAA4UlEQVR4nO3QQRHAIADAMEDIdCIRWVOx8liioNf57DP43rod8BdGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjL6p6AhINcwbMAAAAAElFTkSuQmCC';
const LINK = /^https?:\/\/[^/]+\/am\/rider#[0-9a-f]{64}$/;
const SMALL = { viewport: { width: 320, height: 640 }, hasTouch: true, ...(engine === firefox ? {} : { isMobile: true }) };
const said = (text, values) => Object.entries(values).reduce((all, [name, value]) => all.replaceAll(`{${name}}`, value), text);

const browser = await engine.launch();
try {
  const open = async (who, options = { ...PHONE, ...(engine === firefox ? { isMobile: undefined } : {}) }) => {
    const context = await browser.newContext({ ...options, ...(shots ? { deviceScaleFactor: 2 } : {}) });
    // What the phone offers for sharing: kept here instead of being shown.
    await context.addInitScript(() => { window.shared = []; navigator.share = async (what) => { window.shared.push(what); }; });
    if (SLOW) context.setDefaultTimeout(60_000);
    const page = await context.newPage();
    watch(page, who);
    if (SLOW && who === 'the rider') {
      const session = await context.newCDPSession(page);
      await session.send('Emulation.setCPUThrottlingRate', { rate: 6 });
      await session.send('Network.enable');
      await session.send('Network.emulateNetworkConditions', { offline: false, latency: 400, downloadThroughput: 400 * 1024 / 8, uploadThroughput: 400 * 1024 / 8 });
    }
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
  const checked = async (page, label, small = false) => {
    await accessible(page, label);
    const was = page.viewportSize();
    await page.setViewportSize({ width: 320, height: 640 });
    await fits(page, `${label}, 320 pixels`);
    if (engine === chromium) {
      if (!small) await page.setViewportSize({ width: 360, height: 800 });
      await letters(page, 2);
      await fits(page, `${label}, letters twice as large`);
      await letters(page, 1);
    }
    await page.setViewportSize(was);
  };
  /** A picture on a phone and on a computer, of the page or of a part of it. */
  const shot = async (page, name, lang, part) => {
    if (!shots) return;
    const was = page.viewportSize();
    await page.waitForTimeout(1_100);
    for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', was.width === 320 ? was : PHONE.viewport]]) {
      await page.setViewportSize(size);
      if (part) await part.evaluate((element) => element.scrollIntoView({ block: 'center' }));
      await page.waitForTimeout(150);
      await page.screenshot({ path: `${shots}/rider-link-${name}-${device}-${lang}.png`, fullPage: !part });
    }
    await page.setViewportSize(was);
  };

  // 0. A shop with something to bring; an order of a member, with a photo of the gate, and one
  //    of a guest. Both are packed.
  const shop = await signedIn('the shop', SHOPS['bole-phone-house']);
  const asShop = caller(shop);
  const mine = (await asShop('GET', '/api/v1/me')).body.sellers.find((one) => one.store_slug === 'bole-phone-house');
  const sellerId = mine.seller_id;
  const listing = await shop.evaluate(async ([id, run, cover]) => {
    const csrf = decodeURIComponent((document.cookie.split('; ').find((c) => c.startsWith('markx_csrf=')) || '=').split('=')[1]);
    const categories = await (await fetch('/api/v1/catalog/categories?lang=en')).json();
    const all = (list) => list.flatMap((one) => [one, ...all(one.children ?? [])]);
    const form = new FormData();
    form.append('listing', JSON.stringify({
      category_id: all(categories).at(-1).id, title_en: `Desk lamp ${run} (DEMO)`, title_am: `የጠረጴዛ መብራት ${run} (DEMO)`, description_en: 'A made-up lamp for the demo.', condition: 'new', handmade: false,
      price_santim: 85000, quantity: 5, delivers_by_seller_rider: true, offers_shop_collection: false, accepts_banned_list: true,
    }));
    form.append('photos', new Blob([Uint8Array.from(atob(cover), (c) => c.charCodeAt(0))], { type: 'image/png' }), 'cover.png');
    const answer = await fetch(`/api/v1/seller/${id}/listings?lang=en`, { method: 'POST', body: form, headers: { 'X-MarkX-Client': 'web', 'X-CSRF-Token': csrf } });
    return { status: answer.status, body: await answer.json() };
  }, [sellerId, RUN, COVER]);
  expect(listing.status === 201, `the listing: ${listing.status} ${JSON.stringify(listing.body)}`);
  const worker = spawnSync('uv', ['run', 'python', '-m', 'markx.worker', '--once'], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(worker.status === 0, `the worker pass failed: ${worker.stderr.slice(-400)}`);
  const buyer = await signedIn('the buyer', `0916${String(randomInt(0, 1e6)).padStart(6, '0')}`);
  const guest = await open('the guest');
  await guest.goto(`${BASE}/en/cart`);
  const [asBuyer, asGuest] = [caller(buyer), caller(guest)];
  const zones = await done(asGuest('GET', '/api/v1/delivery/zones'), 'the areas');
  const area = zones.flatMap((zone) => zone.areas ?? []).find((one) => one.name_en === 'Bole Medhanialem') ?? zones.flatMap((zone) => zone.areas ?? [])[0];
  const who = { recipient_name: 'Demo Buyer', phone: '0900000000', phone2: '0900000009', delivery_area_id: area.id, landmark: 'Behind the demo mall, the blue gate', driver_notes: 'Ring twice, the bell is quiet (DEMO)' };
  const deliveries = [{ store_slug: 'bole-phone-house', method: 'seller_rider' }];
  const address = await done(asBuyer('POST', '/api/v1/me/addresses', who), 'the address');
  const gate = await buyer.evaluate(async (id) => {
    const csrf = decodeURIComponent((document.cookie.split('; ').find((c) => c.startsWith('markx_csrf=')) || '=').split('=')[1]);
    const canvas = Object.assign(document.createElement('canvas'), { width: 640, height: 420 });
    const pen = canvas.getContext('2d');
    for (const [colour, ...box] of [['#cfe3ee', 0, 0, 640, 420], ['#b9a88f', 0, 150, 640, 270], ['#2f6db3', 220, 190, 200, 230], ['#1f4d80', 316, 190, 8, 230]]) { pen.fillStyle = colour; pen.fillRect(...box); }
    const form = new FormData();
    form.append('file', await new Promise((go) => canvas.toBlob(go, 'image/png')), 'gate.png');
    return (await fetch(`/api/v1/me/addresses/${id}/gate-photo`, { method: 'POST', body: form, headers: { 'X-MarkX-Client': 'web', 'X-CSRF-Token': csrf } })).status;
  }, address.id);
  expect(gate === 200, `the photo of the gate: ${gate}`);
  await done(asBuyer('PUT', `/api/v1/cart/items/${listing.body.offer_id}`, { quantity: 2 }), 'the cart');
  const quote = await done(asBuyer('POST', '/api/v1/checkout/quote?lang=en', { address_id: address.id, deliveries }), 'the quote');
  const order = await done(asBuyer('POST', '/api/v1/checkout', { address_id: address.id, deliveries, payment_method: 'cash', expected_total_santim: quote.grand_total_santim, idempotency_key: `journey-rider-buyer-${RUN}` }), 'the order');
  const third = { ...who, recipient_name: 'Demo Guest', phone: `0911${String(randomInt(0, 1e6)).padStart(6, '0')}`, phone2: null };
  await done(asGuest('PUT', `/api/v1/cart/items/${listing.body.offer_id}`, { quantity: 1 }), 'the guest\'s cart');
  const guestQuote = await done(asGuest('POST', '/api/v1/checkout/guest/quote?lang=en', { guest: third, deliveries }), 'the guest\'s quote');
  const guestOrder = await done(asGuest('POST', '/api/v1/checkout/guest?lang=en', { guest: third, deliveries, payment_method: 'telebirr', expected_total_santim: guestQuote.grand_total_santim, idempotency_key: `journey-rider-guest-${RUN}` }), 'the guest\'s order');
  const ours = await done(asShop('GET', `/api/v1/seller/${sellerId}/orders`), 'the shop\'s orders');
  const part = (code) => ours.find((one) => one.order_code === code).id;
  const [own, theirs] = [part(order.code), part(guestOrder.order_code)];
  for (const id of [own, theirs]) for (const step of ['confirm', 'ready']) await done(asShop('POST', `/api/v1/seller/${sellerId}/orders/${id}/${step}`, {}), step);

  // 1. The shop sends it, and passes the link on.
  const page = (id, lang = 'en') => `${BASE}/${lang}/seller/${sellerId}/orders/${id}`;
  await shop.goto(page(own), { waitUntil: 'networkidle' });
  await main(shop).getByRole('button', { name: words.en.seller.dispatch }).tap();
  await main(shop).locator('input[name=name]').fill('Demo Rider');
  await main(shop).locator('input[name=phone]').fill('0922000000');
  await main(shop).getByRole('button', { name: words.en.seller.dispatch }).last().tap();
  const panel = main(shop).locator('[data-rider-link]');
  await panel.waitFor();
  expect(await panel.evaluate((one) => [...document.querySelectorAll('main section')].filter((other) => other !== one && other.getBoundingClientRect().top < one.getBoundingClientRect().top && other.getBoundingClientRect().height > 0).length === 0), 'the link does not stand first');
  await shop.waitForTimeout(1_100);
  await panel.getByRole('button', { name: k.send }).tap();
  const [shared] = await shop.evaluate(() => window.shared);
  expect(LINK.test(shared.url) && shared.text.includes(order.code) && shared.text.includes('ማርክኤክስ') && shared.text.includes('MarkX'), `what is shared: ${JSON.stringify(shared)}`);
  for (const nobody of [who.recipient_name, '900000000', who.landmark, 'blue gate']) expect(!shared.text.includes(nobody), 'the words name the buyer');
  await panel.locator('summary').tap();
  const hrefs = await panel.locator('a').evaluateAll((all) => all.map((one) => one.getAttribute('href')));
  expect(['tg://msg_url?', 'whatsapp://send?phone=251922000000&', 'sms:+251922000000?&body='].every((start, at) => hrefs[at].startsWith(start) && decodeURIComponent(hrefs[at]).includes(shared.url)), `the three ways: ${hrefs}`);
  await panel.getByText(k.notOpened).waitFor();
  for (const lang of ['am', 'en']) {
    await shop.goto(page(own, lang), { waitUntil: 'networkidle' });
    await panel.locator('summary').tap();
    await checked(shop, `the link for the rider, on the shop's page (${lang})`);
    await shot(shop, 'shop', lang, panel);
  }
  console.log(`1 ${order.code} is on its way; one press passes the link on, and its words name no buyer`);

  // 2. The rider.
  const link = shared.url.replace(/^https?:\/\/[^/]+/, BASE);
  const road = await open('the rider', SMALL);
  await road.goto(link);
  const ride = main(road);
  await ride.locator('[data-rider=open]').waitFor();
  expect(!road.url().includes('#') && road.url() === `${BASE}/am/rider`, `the link still stands in the address: ${road.url()}`);
  await ride.locator('img').waitFor();
  for (const lang of ['am', 'en']) {
    await road.goto(`${BASE}/${lang}/rider`, { waitUntil: 'networkidle' });
    const t = words[lang].rider;
    await ride.getByText(t.take).waitFor();
    const text = await ride.innerText();
    for (const there of [who.recipient_name, who.landmark, who.driver_notes, '+251900000000', '+251900000009', area[`name_${lang}`], '2 ×', mine.store_name ?? mine.trade_name]) expect(text.includes(there), `the rider does not read “${there}” (${lang})`);
    const calls = await ride.locator('a[href^="tel:"]').evaluateAll((all) => all.map((one) => [one.getAttribute('href'), one.getBoundingClientRect().height]));
    expect(calls.length === 3 && calls.every(([, height]) => height >= 48), `the numbers to call: ${JSON.stringify(calls)}`);
    expect((await ride.locator('[data-to-pay]').innerText()).includes((quote.grand_total_santim / 100).toLocaleString('en')), 'the amount at the door is another one');
    await ride.locator('img').waitFor();
    expect(await ride.locator('img').evaluate((one) => one.naturalWidth > 100), 'the photo of the gate is not there');
    await checked(road, `the rider's page (${lang})`, true);
    await shot(road, 'rider', lang);
  }
  const code = (await done(asBuyer('GET', `/api/v1/me/orders/${order.id}?lang=en`), 'the buyer\'s order')).seller_orders[0].handover_code;
  const hands = async (digits) => {
    await ride.locator('input[name=code]').fill(digits);
    await ride.getByRole('button', { name: r.handedOver }).tap();
  };
  const left = async () => (await done(asShop('GET', `/api/v1/seller/${sellerId}/orders/${own}`), 'the order')).handover_attempts_left;
  const wrong = code === '000000' ? '111111' : '000000';
  // The answer is lost after MarkX has counted; the same press again is not counted again.
  const HANDED = '**/api/v1/rider/handed-over*';
  await road.route(HANDED, async (route) => { await route.fetch(); await route.abort('connectionfailed'); }, { times: 1 });
  connection.drop();
  await hands(wrong);
  await ride.locator('[data-retry]').waitFor();
  connection.back();
  expect(await left() === 4, 'the first wrong code is not counted');
  await ride.locator('[data-retry]').tap();
  await ride.getByText(said(r.wrong, { left: 4 })).waitFor();
  expect(await left() === 4, 'the same press was counted twice');
  await checked(road, 'a wrong code', true);
  await shot(road, 'wrong-code', 'en');
  await road.goto(`${BASE}/am/rider`, { waitUntil: 'networkidle' });
  await ride.locator('input[name=code]').fill(wrong);
  await ride.getByRole('button', { name: words.am.rider.handedOver }).tap();
  await ride.getByText(said(words.am.rider.wrong, { left: 3 })).waitFor();
  expect(await left() === 3, 'the same digits pressed anew are not counted');
  await checked(road, 'a wrong code (am)', true);
  await shot(road, 'wrong-code', 'am');
  await road.goto(`${BASE}/en/rider`, { waitUntil: 'networkidle' });
  // The right one, and the network breaks after MarkX has written it down.
  await road.route(HANDED, async (route) => { await route.fetch(); await route.abort('connectionfailed'); }, { times: 1 });
  connection.drop();
  await hands(code);
  await ride.locator('[data-retry]').waitFor();
  connection.back();
  await ride.locator('[data-retry]').tap();
  await ride.locator('[data-rider=handed_over]').waitFor();
  const over = async (page, label) => {
    const text = await page.locator('body').innerText();
    for (const gone of [who.recipient_name, 'Demo Guest', '900000000', who.landmark, who.driver_notes]) expect(!text.includes(gone), `${label}: “${gone}” still stands there`);
  };
  await over(road, 'after the handover');
  for (const lang of ['am', 'en']) {
    await road.goto(`${BASE}/${lang}/rider`, { waitUntil: 'networkidle' });
    await ride.getByText(words[lang].rider.doneTitle).waitFor();
    await over(road, `after the handover (${lang})`);
    await checked(road, `handed over (${lang})`, true);
    await shot(road, 'handed-over', lang);
  }
  console.log('2 the rider sees the errand on 320 pixels; a lost answer is never counted twice, and it is handed over once');

  // 3. Everybody reads who it was.
  const history = async (page, path, name) => {
    for (const lang of ['am', 'en']) {
      await page.goto(`${BASE}/${lang}${path}`, { waitUntil: 'networkidle' });
      const part = main(page).locator('details').filter({ has: page.locator('summary').filter({ hasText: words[lang].orders.timeline }) }).last();
      await part.locator('summary').click();
      const lines = await part.locator('li').allInnerTexts();
      expect(lines.filter((line) => line.includes(words[lang].orders.byRider)).length === 1, `${name}: ${JSON.stringify(lines)}`);
      await checked(page, `the history: ${name} (${lang})`);
      await shot(page, `history-${name}`, lang, part);
    }
  };
  await history(buyer, `/orders/${order.id}`, 'buyer');
  await history(shop, `/seller/${sellerId}/orders/${own}`, 'shop');
  expect(await panel.count() === 0, 'the link still stands on the shop\'s page');
  const told = (await done(asShop('GET', '/api/v1/me/notifications'), 'the shop\'s messages'));
  expect((told.items ?? told).some((one) => one.template === 'order.rider_handed_over_for_seller'), 'the shop is not told');
  const staff = await open('staff', { viewport: { width: 1280, height: 900 } });
  const refusals = await signInStaff(staff, process.env.MARKX_DEMO_TOTP_SECRET);
  await history(staff, `/admin/orders?code=${order.code}`, 'staff');
  console.log('3 the buyer, the shop and staff read that the rider handed it over');

  // 4. Another order: it did not work.
  await done(asShop('POST', `/api/v1/seller/${sellerId}/orders/${theirs}/dispatch`, {}), 'sent');
  const now = async () => (await done(asShop('GET', `/api/v1/seller/${sellerId}/orders/${theirs}/rider-link`), 'the link')).url?.replace(/^https?:\/\/[^/]+/, BASE);
  const first = await now();
  await road.goto('about:blank');
  await road.goto(first);
  await ride.locator('[data-rider=open]').waitFor();
  await road.goto(`${BASE}/en/rider`, { waitUntil: 'networkidle' });
  await ride.getByText('telebirr').first().waitFor();
  await ride.getByRole('button', { name: r.didNotWork }).tap();
  await ride.getByLabel(r.rider_nobody_there).check();
  await checked(road, 'why it did not work', true);
  await shot(road, 'why', 'en', ride.locator('fieldset'));
  await road.goto(`${BASE}/am/rider`, { waitUntil: 'networkidle' });
  await ride.getByRole('button', { name: words.am.rider.didNotWork }).tap();
  await ride.getByLabel(words.am.rider.rider_nobody_there).check();
  await checked(road, 'why it did not work (am)', true);
  await shot(road, 'why', 'am', ride.locator('fieldset'));
  await ride.getByRole('button', { name: words.am.rider.sendWhy }).tap();
  await ride.locator('[data-rider=not_delivered]').waitFor();
  await over(road, 'after it did not work');
  await shop.goto(page(theirs), { waitUntil: 'networkidle' });
  await main(shop).getByText(o.reason_rider_nobody_there).first().waitFor();
  await main(shop).getByRole('button', { name: words.en.seller.dispatch }).tap();
  await main(shop).getByRole('button', { name: words.en.seller.dispatch }).last().tap();
  await panel.waitFor();
  const second = await now();
  expect(second !== first, 'the parcel goes again with the old link');
  await road.goto('about:blank');
  await road.goto(first);
  await ride.locator('[data-rider=not_delivered]').waitFor();
  await road.goto('about:blank');
  await road.goto(second);
  await ride.locator('[data-rider=open]').waitFor();
  // The shop makes another one: what was sent shows nothing, also on a page that stood open.
  await shop.waitForTimeout(1_100);
  await panel.getByRole('button', { name: k.make }).tap();
  await panel.getByText(k.newAsk).waitFor();
  await shop.waitForTimeout(1_100);
  // The network breaks: "Try again" makes the new link, and does not end the old one.
  const again = [];
  await shop.route('**/rider-link', async (route) => {
    again.push(route.request().method());
    if (again.length > 1) return route.fallback();
    connection.drop();
    return route.abort('connectionfailed');
  });
  await panel.getByRole('button', { name: k.make }).tap();
  await panel.locator('[data-retry]').waitFor();
  connection.back();
  await shop.waitForTimeout(1_100);
  await panel.locator('[data-retry]').tap();
  await panel.getByText(k.notOpened).waitFor();
  expect(JSON.stringify(again) === '["POST","POST"]', `“Try again” did something else: ${again}`);
  await shop.unroute('**/rider-link');
  // An answer about the link before comes late, when another one stands in the same tab.
  await road.goto('about:blank');
  let late;
  await road.route('**/api/v1/rider/look*', async (route) => { await new Promise((go) => { late = go; }); await route.fallback(); }, { times: 1 });
  await road.goto(second);
  await ride.getByText(words.am.email.askingLink).waitFor();
  for (const end = Date.now() + 10_000; !late && Date.now() < end;) await road.waitForTimeout(50);
  await road.evaluate((hash) => { location.hash = hash; }, (await now()).split('#')[1]);
  await ride.locator('[data-rider=open]').waitFor();
  late();
  await road.waitForTimeout(1_500);
  expect(await ride.locator('[data-rider=open]').count() === 1, 'a late answer about another link took this one away');
  // On a slow phone Next.js may write the address back in the very moment another link is opened:
  // that link works all the same (D-163).
  await road.goto('about:blank');
  await road.goto(second);
  await ride.getByText(words.am.apiErrors.rider_link_ended).waitFor();
  await road.evaluate((hash) => { location.hash = hash; history.replaceState(history.state, '', location.pathname); }, (await now()).split('#')[1]);
  await ride.locator('[data-rider=open]').waitFor();
  // Five wrong codes, and the way out: staff give the buyer a new one, and the field comes back.
  for (let left = 4; left >= 0; left -= 1) {
    await ride.locator('input[name=code]').fill(String(100000 + left));
    await ride.getByRole('button', { name: words.am.rider.handedOver }).tap();
    await ride.getByText(left ? said(words.am.rider.wrong, { left }) : words.am.rider.locked).waitFor();
  }
  expect(await ride.locator('input[name=code]').count() === 0, 'after five wrong codes more can be typed');
  await checked(road, 'after five wrong codes', true);
  await ride.getByRole('button', { name: words.am.rider.newCode }).tap();
  await ride.getByText(words.am.rider.notYet).waitFor();
  await done(caller(staff)('POST', `/api/v1/admin/orders/seller-orders/${theirs}/reissue-code`, { reason: 'Demo: the buyer rang.' }), 'a new code');
  await ride.getByRole('button', { name: words.am.rider.newCode }).tap();
  await ride.locator('input[name=code]').waitFor();
  expect(await ride.getByText(words.am.rider.locked).count() === 0 && await road.evaluate(() => document.activeElement?.getAttribute('name')) === 'code', 'with a new code the page still says that nothing can be typed, or the keyboard is elsewhere');
  // Yet another link, for what comes next.
  await done(asShop('POST', `/api/v1/seller/${sellerId}/orders/${theirs}/rider-link`), 'another link');
  await road.goto(`${BASE}/en/rider`, { waitUntil: 'networkidle' });
  await ride.getByText(words.en.apiErrors.rider_link_ended).waitFor();
  await over(road, 'a link that was replaced');
  await checked(road, 'a link that does not work', true);
  await shot(road, 'ended', 'en');
  await road.goto(first.replace('/am/', '/am/').replace(/#.*/, `#${'0'.repeat(64)}`));
  await ride.getByText(words.am.apiErrors.rider_link_ended).waitFor();
  await shot(road, 'ended', 'am');
  // Staff see the link that works, and pass it on.
  for (const lang of ['am', 'en']) {
    await staff.goto(`${BASE}/${lang}/admin/orders?code=${guestOrder.order_code}`, { waitUntil: 'networkidle' });
    const desk = main(staff).locator('[data-staff-rider-link]');
    await desk.getByRole('button', { name: words[lang].riderLink.staffShow }).click();
    await desk.getByRole('button', { name: words[lang].riderLink.send }).click();
    const [passed] = await staff.evaluate(() => window.shared);
    expect(passed.url.endsWith((await now()).split('#')[1]), 'staff pass on another link');
    await checked(staff, `staff see the link (${lang})`);
    await shot(staff, 'staff', lang, desk);
  }
  // The shop ends it; the delivery goes on without it.
  await shop.goto(page(theirs), { waitUntil: 'networkidle' });
  await panel.getByRole('button', { name: k.end }).tap();
  await panel.getByText(k.endAsk).waitFor();
  await shop.waitForTimeout(1_100);
  await panel.getByRole('button', { name: k.end }).tap();
  await panel.getByText(k.ended).waitFor();
  expect(await now() === undefined, 'the link still works');
  await done(asShop('POST', `/api/v1/seller/${sellerId}/orders/${theirs}/delivery-failed`, { reason: 'Demo: the end of the journey.' }), 'failed');
  await done(asShop('POST', `/api/v1/seller/${sellerId}/orders/${theirs}/return`, { reason: 'Demo: the end of the journey.' }), 'returned');
  console.log('4 it did not work: the shop reads why, sends it again with a new link, makes another and ends it; staff can pass it on');

  if (engine === chromium && !SLOW) {
    const weight = await weigh(browser, undefined, '/am/rider');
    console.log(`  ${weightOf(weight)}`);
    expect(weight.all <= 210 && weight.script <= 170, 'the rider\'s page is too heavy');
  }
  nothingElseWentWrong([
    ...Array(10).fill(['the rider', 409]),
    ...Array(refusals).fill(['staff', 401]),
  ]);
} finally {
  await browser.close();
}
