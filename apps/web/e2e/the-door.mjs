// The rider finds the door (D-164), in a real browser against a running API (8000) and web app
// (3000) filled by scripts/seed_demo.py (DEMO data):
//
//   MARKX_DEMO_TOTP_SECRET=SECRET node e2e/the-door.mjs [screenshot-folder]
//   MARKX_BROWSER=chromium|webkit|firefox
//
// 1. A buyer writes an address and presses "Use the place where I am now": the phone does not allow
//    it, then does not know it exactly enough, then gives it; it is taken away and taken again. The
//    saved address says that it has one, and what is beside the photo of the gate is exact.
// 2. A guest does the same at checkout and orders. No page asks the phone before the press, and no
//    number of the point stands on any page.
// 3. The shop sees no map before it accepts, and afterwards "Open the map" and both numbers, each
//    with a button; the rider sees the map with the link. It opens the phone's own map.
// 4. The rider says that it did not work: the buyer reads that the rider said so, staff too. The shop
//    sends it again with one press for the same rider; the history keeps who it was each time, and
//    staff read it in Amharic.
//
// English and Amharic, axe on every page that changed, 320 pixels, letters twice as large. Names, numbers and places are made up.
import { randomInt } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

import { accessible, BASE, caller, expect, findOffers, fits, letters, main, nothingElseWentWrong, PHONE, SHOPS, signIn, signInStaff, watch } from './phone.mjs';

const { chromium, webkit, firefox } = createRequire(import.meta.url)('playwright');
const engine = { chromium, webkit, firefox }[process.env.MARKX_BROWSER || 'chromium'];
const shots = process.argv[2];
const words = Object.fromEntries(['en', 'am'].map((lang) => [lang, JSON.parse(readFileSync(new URL(`../messages/${lang}.json`, import.meta.url), 'utf8'))]));
const said = (text, values) => Object.entries(values).reduce((all, [name, value]) => all.replaceAll(`{${name}}`, value), text);
// Somewhere in the middle of the town, and nobody's door.
const POINT = { latitude: 9.0123, longitude: 38.7654 };
const ANDROID = 'Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Mobile Safari/537.36';
const IPHONE = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1';

const browser = await engine.launch();
try {
  const open = async (who, more = {}) => {
    const context = await browser.newContext({ ...PHONE, ...(engine === firefox ? { isMobile: undefined } : {}), ...(shots ? { deviceScaleFactor: 2 } : {}), ...more });
    // How often the phone was asked where it is.
    await context.addInitScript(() => {
      window.asked = 0;
      const { watchPosition } = Geolocation.prototype;
      Geolocation.prototype.watchPosition = function (...all) { window.asked += 1; return watchPosition.apply(this, all); };
    });
    const page = await context.newPage();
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
    const was = page.viewportSize();
    await page.setViewportSize({ width: 320, height: 640 });
    await fits(page, `${label}, 320 pixels`);
    if (engine === chromium) {
      await page.setViewportSize(PHONE.viewport);
      await letters(page, 2);
      await fits(page, `${label}, letters twice as large`);
      await letters(page, 1);
    }
    await page.setViewportSize(was);
  };
  const shot = async (page, name, lang, part) => {
    if (!shots) return;
    const was = page.viewportSize();
    for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
      await page.setViewportSize(size);
      await part.evaluate((element) => element.scrollIntoView({ block: 'center' }));
      await page.waitForTimeout(400);
      // No picture shows a code that opened something, not even in the demo data.
      await page.locator('[data-handover-code] .price').evaluateAll((all) => all.forEach((one) => { one.textContent = '• • •'; }));
      await page.screenshot({ path: `${shots}/the-door-${name}-${device}-${lang}.png` });
    }
    await page.setViewportSize(was);
  };
  const noNumbers = async (page, label) => {
    const text = `${await page.locator('body').innerText()} ${await page.locator('input').evaluateAll((all) => all.map((one) => one.value).join(' '))}`;
    expect(!/9\.0123|38\.7654/.test(text), `${label}: the numbers of the point stand there`);
  };
  const place = (page) => main(page).locator('[data-place]');
  const became = (page, state) => main(page).locator(`[data-place=${state}]`).waitFor({ timeout: 30_000 });
  const allow = async (page, accuracy) => {
    await page.context().grantPermissions(['geolocation'], { origin: BASE });
    await page.context().setGeolocation({ ...POINT, accuracy });
  };

  // 1. A buyer with an account writes an address.
  const buyer = await open('the buyer');
  await buyer.goto(`${BASE}/en/sign-in?next=/en/cart`);
  await signIn(buyer, `0916${String(randomInt(0, 1e6)).padStart(6, '0')}`);
  await buyer.waitForURL(`${BASE}/en/cart`);
  const p = words.en.place;
  await buyer.goto(`${BASE}/en/account?show=addresses`, { waitUntil: 'networkidle' });
  await place(buyer).waitFor();
  await buyer.getByText(p.hint).waitFor();
  expect(await buyer.evaluate(() => window.asked) === 0, 'the phone was asked before anybody pressed');
  await buyer.fill('input[name=recipient]', 'Demo Buyer');
  await buyer.fill('input[name=phone]', '0900000000');
  await buyer.selectOption('select[name=area]', { index: 1 });
  await buyer.fill('input[name=landmark]', 'Behind the demo mall, the blue gate');
  // Not allowed. (WebKit says nothing at all then, until the time is over.)
  if (engine === chromium) {
    await place(buyer).getByRole('button', { name: p.now }).tap();
    await became(buyer, 'failed');
    await buyer.getByText(p.failed).waitFor();
    await checked(buyer, 'the phone gave no place');
  }
  if (engine === chromium) {
    await allow(buyer, 900);
    await place(buyer).getByRole('button', { name: p.now }).tap();
    await became(buyer, 'asking');
    await buyer.getByText(p.asking).waitFor();
    // Whoever saves now is led back: the address would go without its place.
    await main(buyer).getByRole('button', { name: words.en.checkout.saveAddress }).tap();
    expect(await buyer.evaluate(() => document.activeElement?.getAttribute('data-place')) === 'asking' && (await done(caller(buyer)('GET', '/api/v1/me/addresses'), 'the addresses')).length === 0, 'an address was saved while the phone was still looking');
    await checked(buyer, 'the phone looks for the place');
    // Another area ends the search, and so does the button.
    await buyer.selectOption('select[name=area]', { index: 2 });
    await became(buyer, 'none');
    await buyer.selectOption('select[name=area]', { index: 1 });
    await place(buyer).getByRole('button', { name: p.now }).tap();
    await place(buyer).getByRole('button', { name: p.without }).tap();
    await became(buyer, 'none');
    await place(buyer).getByRole('button', { name: p.now }).tap();
    await became(buyer, 'inexact');
    await buyer.getByText(p.inexact).waitFor();
  }
  await allow(buyer, 12);
  await place(buyer).getByRole('button', { name: p.now }).tap();
  await became(buyer, 'taken');
  await checked(buyer, 'an address with the place of the phone');
  await noNumbers(buyer, 'the form');
  await buyer.waitForTimeout(1_100);
  await place(buyer).getByRole('button', { name: p.away }).tap();
  await became(buyer, 'away');
  await buyer.getByText(p.gone).waitFor();
  await place(buyer).getByRole('button', { name: p.now }).tap();
  await became(buyer, 'taken');
  // Another part of the town: the point does not go with it.
  await buyer.selectOption('select[name=area]', { index: 2 });
  await became(buyer, 'away');
  await place(buyer).getByRole('button', { name: p.now }).tap();
  await became(buyer, 'taken');
  await main(buyer).getByRole('button', { name: words.en.checkout.saveAddress }).tap();
  await buyer.getByText(words.en.account.placeThere).waitFor();
  const asBuyer = caller(buyer);
  const [saved] = await done(asBuyer('GET', '/api/v1/me/addresses'), 'the addresses');
  expect(saved.latitude === POINT.latitude && saved.longitude === POINT.longitude, `the point that is saved: ${saved.latitude} ${saved.longitude}`);
  expect(await place(buyer).getAttribute('data-place') === 'none', 'the next address begins with the point of the one before');
  for (const lang of ['am', 'en']) {
    await buyer.goto(`${BASE}/${lang}/account?show=addresses`, { waitUntil: 'networkidle' });
    await buyer.getByText(words[lang].account.placeThere).waitFor();
    const gate = main(buyer).locator('details').filter({ hasText: words[lang].account.gateLead }).first();
    await gate.locator('summary').tap();
    await gate.getByText(words[lang].account.gateLead).waitFor();
    await noNumbers(buyer, 'the saved address');
    await checked(buyer, `a saved address with its place (${lang})`);
    await shot(buyer, 'saved', lang, gate);
    await main(buyer).locator('summary').filter({ hasText: words[lang].account.addressAdd }).tap();
    await shot(buyer, 'address', lang, place(buyer));
  }
  await main(buyer).getByRole('button', { name: words.en.account.placeAway }).tap();
  await buyer.getByText(words.en.account.placeGone).waitFor();
  await buyer.getByText(words.en.account.placeThere).waitFor({ state: 'detached' });
  expect((await done(asBuyer('GET', '/api/v1/me/addresses'), 'the addresses'))[0].latitude === null, 'the point is still there');
  console.log('1 the phone is asked only after the press; the point is taken, taken away and saved, and its numbers stand nowhere');

  // 2. A guest at checkout.
  const guest = await open('the guest', { userAgent: ANDROID });
  await guest.goto(`${BASE}/en/cart`);
  const asGuest = caller(guest);
  const found = await findOffers(asGuest, (offers) => offers.slice(0, 1));
  await done(asGuest('PUT', `/api/v1/cart/items/${found.offers[0].id}`, { quantity: 1 }), 'the cart');
  await allow(guest, 25);
  for (const lang of ['am', 'en']) {
    await guest.goto(`${BASE}/${lang}/checkout/guest`, { waitUntil: 'networkidle' });
    await place(guest).waitFor();
    expect(await guest.evaluate(() => window.asked) === 0, 'the phone was asked before the guest pressed');
    await guest.fill('input[name=recipient]', 'Demo Guest');
    await guest.fill('input[name=phone]', `09000001${String(randomInt(0, 100)).padStart(2, '0')}`);
    await guest.selectOption('select[name=area]', { label: lang === 'am' ? 'ቦሌ መድኃኔዓለም' : 'Bole Medhanialem' });
    await guest.fill('input[name=landmark]', 'Behind the demo mall, the green gate');
    await shot(guest, 'guest-before', lang, place(guest));
    await place(guest).getByRole('button', { name: words[lang].place.now }).tap();
    await became(guest, 'taken');
    await noNumbers(guest, 'the guest\'s checkout');
    await checked(guest, `a guest's address with the place (${lang})`);
    await shot(guest, 'guest', lang, place(guest));
  }
  await main(guest).getByRole('button', { name: words.en.checkout.review }).tap();
  await main(guest).getByRole('button', { name: words.en.checkout.place }).tap();
  await guest.locator('[data-guest-link]').waitFor();
  const link = (await guest.locator('[data-guest-link]').innerText()).trim();
  const code = (await guest.locator('#guest-placed').innerText()).match(/MX-[0-9A-Z]{6}/)[0];
  await guest.goto(link, { waitUntil: 'networkidle' });
  await noNumbers(guest, 'the page behind the guest\'s link');
  console.log(`2 the guest's order ${code} went out with the place where the phone was`);

  // 3. The shop, and the rider.
  const shop = await open('the shop', { userAgent: ANDROID });
  await shop.goto(`${BASE}/en/sign-in?next=/en/cart`);
  await signIn(shop, SHOPS[found.store]);
  await shop.waitForURL(`${BASE}/en/cart`);
  const asShop = caller(shop);
  const sellerId = (await asShop('GET', '/api/v1/me')).body.sellers.find((one) => one.store_slug === found.store).seller_id;
  const theirs = (await done(asShop('GET', `/api/v1/seller/${sellerId}/orders`), 'the shop\'s orders')).find((one) => one.order_code === code);
  // A second number, as an order from the API may have one.
  const base = `/api/v1/seller/${sellerId}/orders/${theirs.id}`;
  const page = (lang = 'en') => `${BASE}/${lang}/seller/${sellerId}/orders/${theirs.id}`;
  await shop.goto(page(), { waitUntil: 'networkidle' });
  expect(await shop.locator('[data-map]').count() === 0, 'the shop sees the map before it accepts');
  for (const step of ['confirm', 'ready']) await done(asShop('POST', `${base}/${step}`, {}), step);
  for (const lang of ['am', 'en']) {
    await shop.goto(page(lang), { waitUntil: 'networkidle' });
    const map = main(shop).locator('[data-map]');
    expect((await map.innerText()).trim() === words[lang].rider.openMap && await map.getAttribute('href') === `geo:${POINT.latitude},${POINT.longitude}?q=${POINT.latitude},${POINT.longitude}`, `the map on an Android phone: ${await map.getAttribute('href')}`);
    const calls = await main(shop).locator('section').filter({ has: shop.locator('[data-map]') }).locator('a[href^="tel:"]').evaluateAll((all) => all.map((one) => [one.innerText, one.getBoundingClientRect().height]));
    expect(calls.length === 1 && calls[0][0].startsWith(words[lang].rider.callBuyer) && calls[0][1] >= 48, `the button to call the buyer: ${JSON.stringify(calls)}`);
    await noNumbers(shop, 'the shop\'s page');
    await checked(shop, `the shop opens the map (${lang})`);
    await shot(shop, 'shop', lang, map);
  }
  await main(shop).getByRole('button', { name: words.en.seller.dispatch }).tap();
  expect(await main(shop).getByText('The same rider as before').count() === 0, 'a rider of before is offered for the first time out');
  await main(shop).locator('input[name=name]').fill('Demo Rider');
  await main(shop).locator('input[name=phone]').fill('0922000000');
  await main(shop).getByRole('button', { name: words.en.seller.dispatch }).last().tap();
  await main(shop).locator('[data-rider-link]').waitFor();
  const errand = async () => (await done(asShop('GET', `${base}/rider-link`), 'the link')).url.replace(/^https?:\/\/[^/]+/, BASE);
  const rider = await open('the rider', { userAgent: IPHONE, viewport: { width: 320, height: 640 } });
  await rider.goto(await errand());
  await main(rider).locator('[data-rider=open]').waitFor();
  for (const lang of ['am', 'en']) {
    await rider.goto(`${BASE}/${lang}/rider`, { waitUntil: 'networkidle' });
    const map = main(rider).locator('[data-map]');
    await map.waitFor();
    expect((await map.getAttribute('href')).startsWith(`https://maps.apple.com/?ll=${POINT.latitude},${POINT.longitude}&q=`), `the map on an iPhone: ${await map.getAttribute('href')}`);
    await noNumbers(rider, 'the rider\'s page');
    await checked(rider, `the rider opens the map (${lang})`);
    await shot(rider, 'rider', lang, map);
  }
  console.log('3 the shop and the rider open the phone\'s own map, and call the buyer with one press');

  // 4. It did not work, and it goes once more.
  await main(rider).getByRole('button', { name: words.en.rider.didNotWork }).tap();
  await main(rider).getByLabel(words.en.rider.rider_nobody_there).check();
  await main(rider).getByRole('button', { name: words.en.rider.sendWhy }).tap();
  await main(rider).locator('[data-rider=not_delivered]').waitFor();
  for (const lang of ['am', 'en']) {
    await guest.goto(link.replace('/en/', `/${lang}/`), { waitUntil: 'networkidle' });
    await main(guest).getByText(words[lang].received.why_failed_rider).waitFor();
    expect(await main(guest).getByText(words[lang].received.why_failed, { exact: true }).count() === 0, 'the buyer reads that the shop said so');
    await checked(guest, `the rider said that it did not work (${lang})`);
    await shot(guest, 'said-by-rider', lang, main(guest).locator('[data-received]'));
    await shop.goto(page(lang), { waitUntil: 'networkidle' });
    await main(shop).getByRole('button', { name: words[lang].seller.dispatch }).tap();
    const same = main(shop).getByRole('button', { name: said(words[lang].seller.riderSame, { who: 'Demo Rider · +251922000000' }) });
    await same.tap();
    expect(await main(shop).locator('input[name=name]').inputValue() === 'Demo Rider' && await main(shop).locator('input[name=phone]').inputValue() === '+251922000000', 'the same rider is not taken');
    await checked(shop, `the same rider once more (${lang})`);
    await shot(shop, 'same-rider', lang, same);
  }
  await main(shop).getByRole('button', { name: words.en.seller.dispatch }).last().tap();
  await main(shop).locator('[data-rider-link]').waitFor();
  await done(asShop('POST', `${base}/delivery-failed`, { reason: 'Demo: nobody opened.' }), 'failed again');
  const staff = await open('staff', { viewport: { width: 1280, height: 900 } });
  const refusals = await signInStaff(staff, process.env.MARKX_DEMO_TOTP_SECRET);
  for (const lang of ['am', 'en']) {
    await staff.goto(`${BASE}/${lang}/admin/orders?code=${code}`, { waitUntil: 'networkidle' });
    const same = main(staff).getByRole('button', { name: said(words[lang].seller.riderSame, { who: 'Demo Rider · +251922000000' }) });
    await same.click();
    expect(await main(staff).locator('input[name=name]').inputValue() === 'Demo Rider' && await main(staff).locator('input[name=phone]').inputValue() === '+251922000000', 'the same rider is not taken by staff');
    await checked(staff, `staff send it with the same rider (${lang})`);
    await shot(staff, 'staff-same-rider', lang, same);
  }
  await done(asShop('POST', `${base}/dispatch`, { rider_name: 'Other Rider' }), 'with another one');
  for (const [who, on, path] of [['shop', shop, `/seller/${sellerId}/orders/${theirs.id}`], ['staff', staff, `/admin/orders?code=${code}`]]) {
    for (const lang of ['am', 'en']) {
      await on.goto(`${BASE}/${lang}${path}`, { waitUntil: 'networkidle' });
      const history = main(on).locator('details').filter({ has: on.locator('summary').filter({ hasText: words[lang].orders.timeline }) }).last();
      await history.locator('summary').click();
      const text = await history.innerText();
      const riders = [...text.matchAll(/Demo Rider · \+251922000000|Other Rider/g)].map(([one]) => one);
      expect(JSON.stringify(riders) === JSON.stringify(['Demo Rider · +251922000000', 'Demo Rider · +251922000000', 'Other Rider']), `who took it each time (${who}, ${lang}): ${riders}`);
      if (who === 'staff') {
        for (const one of ['buyer', 'seller']) expect(text.includes(words[lang].labels.author[one]), `the history does not say “${words[lang].labels.author[one]}”`);
        if (lang === 'am') expect(!/\b(buyer|seller|staff|system)\b/.test(text), `English words in the Amharic history: ${text}`);
      }
      await checked(on, `the history with its riders: ${who} (${lang})`);
      await shot(on, `history-${who}`, lang, history);
    }
  }
  const read = await (async () => { await guest.goto(link, { waitUntil: 'networkidle' }); await main(guest).locator('summary').filter({ hasText: words.en.orders.timeline }).tap(); return main(guest).innerText(); })();
  expect(!read.includes('Demo Rider'), 'the buyer reads of the rider of before');
  await done(asShop('POST', `${base}/delivery-failed`, { reason: 'Demo: the end of the journey.' }), 'failed');
  await done(asShop('POST', `${base}/return`, { reason: 'Demo: the end of the journey.' }), 'returned');
  console.log('4 the buyer reads that the rider said it; the same rider goes with one press, and the history keeps each one');
  nothingElseWentWrong([...Array(refusals).fill(['staff', 401])]);
} finally {
  await browser.close();
}
console.log('the rider finds the door: PASSED');
