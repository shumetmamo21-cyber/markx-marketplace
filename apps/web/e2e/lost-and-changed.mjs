// What is lost or changes on the way (D-124): the connection drops, somebody
// signs out in another tab, a shop changes what it offers, an order moves on
// while a page still shows it as it was. Each time MarkX says what is true
// now; nothing that was typed, chosen or ordered is passed over without a
// word, and nothing is done twice. In a real browser on phones with a touch
// screen, against a running API (8000) and web app (3000) filled by
// scripts/seed_demo.py (DEMO data):
//
//   node e2e/lost-and-changed.mjs [screenshot-folder]
//
// 1. A shop lists an item. The first time nothing arrives, and "Try again"
//    sends it; the second time only the answer is lost, and "Try again" finds
//    the listing instead of publishing it twice.
// 2. A price is typed on the shop's offers, and then the offer is paused and
//    started again: the row says so, and that the price waits for "Save".
// 3. A number in the cart whose change was lost is sent again as it was
//    chosen. "Continue to checkout" does not pass over the words for a shop
//    that makes the item: none are asked for, new ones are saved, and the
//    review names them with the goods.
// 4. While the price is asked the cart cannot be read: no review, and a way to
//    try again. The buyer has signed out in another tab: checkout says that,
//    at "Review" and for another address, not that the cart is empty; signed
//    in again, everything is there. MarkX switches off the sub-city of an
//    address: said in words, with nothing to try again.
// 5. A shop brings its goods again since the page was opened: what stood
//    chosen is what is reviewed and ordered. Three open orders are all somebody
//    new may have; the refusal goes once another payment is chosen, and the
//    review stays. It does not stay where that is chosen while the order is on
//    its way and then lost. A cart that was emptied in another tab is read out.
// 6. The shop has that order open twice: "Accept the order" stands on the
//    first screen of a low phone, in both languages; accepted in one tab, the
//    other says that it had moved on, and goes on from there.
// 7. The buyer cancels it and leaves the page at once: the buttons of the next
//    page wait a moment, not for an answer that was meant for the old one.
// 8. A guest's order arrives and its answer does not. Then the guest changes
//    the address: the page says that the order is as it was sent first, and
//    how that was; with letters twice as large, on a phone 320 pixels wide.
// 9. A manager leaves the shop's team, after a question; the account says that
//    it is done, and the shop's pages are closed.
//
// The pages are checked by axe. Each run makes two new accounts, a listing,
// which it ends again, an order, which its buyer cancels, and a guest's, which
// the shop declines; the shop's stock is what it was.
import { spawnSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { mkdirSync } from 'node:fs';
import { createRequire } from 'node:module';
import { join } from 'node:path';

import { accessible, BASE, between, birr, caller, connection, expect, findOffers, fits, inSight, joinTeam, letters, main, menu, nothingElseWentWrong, PHONE, readOut, same, SHOPS, signIn, until, watch, types } from './phone.mjs';
import { choosePlace } from './place.mjs';
import { BRAND, SHORT } from './name.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
if (shots) mkdirSync(shots, { recursive: true });
const [BUYER, MANAGER, GUEST] = ['0924', '0925', '0926'].map((begin) => `${begin}${randomInt(100000, 1000000)}`);
const NAME = 'Selam Demo';
// One word of each is longer than a phone is wide.
const TITLE = `Demo belt ${randomInt(100000, 1000000)} cutanddyedandstitchedbyhandinthreecolours`;
const LINK = 'maps.example/nexttotheoldcinemabehindthebluepharmacy';
const NOTE = 'Black, with the letters S.D. (DEMO)';
const [BAKERY, SCHOOL] = ['Beside the demo bakery', 'Behind the demo school'];

const shot = async (page, name) => (shots ? page.screenshot({ path: join(shots, `changed-${name}.png`) }) : null);
const button = (part, name) => part.getByRole('button', { name, exact: true });
const alert = (part, words) => part.getByRole('alert').filter({ hasText: words });
const words = async (part) => (await part.innerText()).replace(/\s+/g, ' ');

/** One API address of a page: `answer` decides what becomes of each call. */
async function atTheApi(page, address, method, answer) {
  const each = (route) => (route.request().method() === method ? answer(route) : route.fallback());
  await page.route(address, each);
  return () => page.unroute(address, each);
}
const lose = (route) => route.abort('connectionfailed');
/** It arrives, and the answer does not. */
const loseAnswer = async (route) => {
  await route.fetch();
  await lose(route);
};

const browser = await chromium.launch();
try {
  const context = await browser.newContext(PHONE);
  const page = await context.newPage();
  watch(page, 'buyer');
  await page.goto(`${BASE}/en/sign-in?next=/en/account?show=menu`);
  await signIn(page, BUYER);
  await page.waitForURL(menu);
  const call = caller(page);
  const { store, offers: [offer] } = await findOffers(call, ([one]) => (one.price_santim < 2_000_000 ? [one] : null));

  // 1. A listing that is sent three times and is there once.
  const shopContext = await browser.newContext(PHONE);
  const shop = await shopContext.newPage();
  watch(shop, 'shop');
  await shop.goto(`${BASE}/en/sign-in?next=/en/account?show=menu`);
  await signIn(shop, SHOPS[store]);
  await shop.waitForURL(menu);
  const shopCalls = caller(shop);
  const { seller_id: sellerId, trade_name: shopName } = (await shopCalls('GET', '/api/v1/me')).body.sellers.find((one) => one.store_slug === store);
  const [overview, own] = [`${BASE}/en/seller/${sellerId}`, `/api/v1/seller/${sellerId}`];
  const done = async (answer, what) => {
    const { status, body } = await answer;
    expect(status < 300, `${what}: ${status} ${JSON.stringify(body)}`);
    return body;
  };
  await shop.goto(`${overview}/listings/new`);
  const picture = await shop.evaluate(() => {
    const canvas = Object.assign(document.createElement('canvas'), { width: 640, height: 480 });
    const pen = canvas.getContext('2d');
    pen.fillStyle = '#0b4f3a';
    pen.fillRect(0, 0, 640, 480);
    return canvas.toDataURL('image/png').split(',')[1];
  });
  await shop.setInputFiles('input[name=photos]', { name: 'belt.png', mimeType: 'image/png', buffer: Buffer.from(picture, 'base64') });
  await shop.getByLabel('Title', { exact: true }).fill(TITLE);
  await shop.locator('select[name=category_id]').selectOption({ label: 'Handmade and crafts' });
  await shop.getByLabel('Description', { exact: true }).fill('A belt, cut and stitched by hand (DEMO).');
  await shop.getByLabel('Price in birr').fill('850');
  await shop.getByLabel('Made to order', { exact: true }).check();
  await shop.getByLabel('Days you need to make one (1 to 90)').fill('5');
  await shop.getByLabel('Your own rider delivers').check();
  await shop.getByLabel(new RegExp(String.raw`^I have read the list of things never sold on ${BRAND}`)).check();
  let sent = 0;
  const listingsBack = await atTheApi(shop, /\/api\/v1\/seller\/[^/]+\/listings\?/, 'POST', (route) => {
    sent += 1;
    return sent === 1 ? lose(route) : loseAnswer(route);
  });
  const sendAgain = button(main(shop), 'Try again');
  connection.drop();
  await button(shop, 'Publish listing').tap();
  await sendAgain.waitFor();
  await sendAgain.tap();
  for (let n = 0; n < 100 && sent < 2; n += 1) await shop.waitForTimeout(100);
  await sendAgain.tap();
  await shop.waitForURL(/\/listings\/[0-9a-f-]{36}\?created=before$/, { timeout: 15_000 }).catch(() => { throw new Error(`a listing whose answer was lost was sent ${sent} times, and is not found again: ${shop.url()}`); });
  connection.back();
  await listingsBack();
  await main(shop).getByText('Your listing had already arrived when the connection dropped. This is how it was sent then.').waitFor();
  await accessible(shop, 'a listing that had arrived before (en)');
  await shot(shop, 'listing-found');
  const belts = (await done(shopCalls('GET', `${own}/listings?lang=en`), 'the listings')).filter(({ title }) => title === TITLE);
  expect(sent === 2 && belts.length === 1, `the listing was sent ${sent} times and is there ${belts.length} times`);
  const [belt] = belts;
  // One worker pass prepares its photo: buyers see it from then on.
  const worker = spawnSync('uv', ['run', 'python', '-m', 'markx.worker', '--once'], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(worker.status === 0, `the worker pass failed: ${`${worker.stdout}${worker.stderr}`.slice(-600)}`);
  console.log('1 a listing that never arrived is sent again; one whose answer was lost is found, and is there once');

  // 2. A typed price, and a tap on another button.
  const beltOffer = `${own}/offers/${belt.offer_id}`;
  const price = async () => (await done(shopCalls('GET', beltOffer), 'the offer')).price_santim;
  await shop.goto(`${overview}/offers`);
  const row = main(shop).locator('li', { hasText: TITLE });
  const typed = row.locator('input[name=price]');
  const waits = row.getByRole('status').filter({ hasText: 'The price or stock you typed is not saved yet. Tap “Save”.' });
  const saved = row.getByText('Saved', { exact: true });
  await typed.fill('900');
  for (const [name, said] of [['Pause', 'Paused. Buyers do not see it now.'], ['Resume', 'Live again.']]) {
    await button(row, name).tap();
    await row.getByRole('status').filter({ hasText: said }).waitFor();
    await waits.waitFor();
    expect((await saved.count()) === 0 && (await typed.inputValue()) === '900' && (await price()) === 85_000, `after "${name}": the typed price is ${await typed.inputValue()}, ${BRAND} has ${await price()}`);
  }
  await accessible(shop, 'an offer with a price that is not saved (en)');
  await shot(shop, 'price-waits');
  await button(row, 'Save').tap();
  await saved.waitFor();
  expect((await waits.count()) === 0 && (await price()) === 90_000, `after "Save" ${BRAND} has ${await price()}`);
  console.log('2 "Pause" and "Resume" say what they did, and that the typed price waits for "Save"; then it is saved');

  // 3. The cart. The shop has enough of the phone for what follows.
  const theirs = `${own}/offers/${offer.id}`;
  const shelf = await done(shopCalls('GET', theirs), 'the phone');
  const setStock = (on_hand) => done(shopCalls('PUT', `${theirs}/stock`, { on_hand }), 'the stock');
  const setRider = (delivers_by_seller_rider) => done(shopCalls('PATCH', theirs, { delivers_by_seller_rider }), 'how the shop delivers');
  await setStock(shelf.on_hand + 5);
  const zones = await done(call('GET', '/api/v1/delivery/zones'), 'the areas');
  const areaIn = (code) => zones.find((zone) => zone.code === code).areas.find((area) => area.is_active);
  for (const [landmark, code] of [[BAKERY, 'bole'], [SCHOOL, 'piassa']]) await done(call('POST', '/api/v1/me/addresses', { recipient_name: NAME, phone: BUYER, delivery_area_id: areaIn(code).id, landmark }), 'an address');
  const put = (id, body) => done(call('PUT', `/api/v1/cart/items/${id}?lang=en`, body), 'the cart');
  await put(belt.offer_id, { quantity: 1, note: 'Brown (DEMO).' });
  const items = async () => (await done(call('GET', '/api/v1/cart?lang=en'), 'the cart')).groups.flatMap((group) => group.items);
  const { product_name: phone } = (await put(offer.id, { quantity: 1 })).groups[0].items.find((item) => item.offer_id === offer.id);
  const again = button(main(page), 'Try again');
  await page.goto(`${BASE}/en/cart`);
  const number = main(page).locator('li', { hasText: phone });
  const numbersBack = await atTheApi(page, /\/api\/v1\/cart\/items\//, 'PUT', lose);
  connection.drop();
  await types(number, 2);
  await again.waitFor();
  await numbersBack();
  connection.back();
  await again.tap();
  await until(page, () => document.querySelector('header [data-cart-count]')?.textContent === '3', null, '"Try again" does not send the number that was chosen');
  expect((await items()).find((item) => item.offer_id === offer.id).quantity === 2, `${BRAND} has another number than the one that was chosen`);
  await types(number, 1);
  await until(page, () => document.querySelector('header [data-cart-count]')?.textContent === '2', null, 'one phone less');
  const note = main(page).getByLabel('Your note to the shop');
  const onward = main(page).getByRole('link', { name: 'Continue to checkout' });
  await note.fill('');
  await onward.tap();
  await until(page, () => document.activeElement?.name === 'note', null, 'without words for the shop "Continue to checkout" does not ask for them');
  expect(new URL(page.url()).pathname === '/en/cart', `without words for the shop the cart leads on to ${page.url()}`);
  await note.fill(NOTE);
  await onward.tap();
  await page.waitForURL(`${BASE}/en/checkout`);
  await main(page).getByText(`Your note to the shop: ${NOTE}`).waitFor();
  expect((await items()).find((item) => item.offer_id === belt.offer_id).note === NOTE, 'the words for the shop were passed over');
  console.log('3 the cart: a lost number is sent again as it was chosen; empty words for the shop are asked for, new ones saved by "Continue to checkout"');

  // 4. Checkout without the cart, without the buyer, and without an area.
  const bar = page.locator('.buy-bar');
  const reviewIt = button(page.locator('[data-so-far]'), 'Review');
  const review = main(page).getByRole('heading', { name: '4. Review and place the order' });
  const reviewed = main(page).locator('section[aria-labelledby=step4]');
  const [rider, collect] = [/The shop's rider/, /Collect at the shop/].map((name) => main(page).getByLabel(name));
  const address = (landmark) => main(page).locator('label', { hasText: landmark }).locator('input[name=address]');
  const [notEmpty, noAgain] = [async () => (await main(page).getByText('Your cart is empty.').count()) === 0, async () => (await again.count()) === 0];
  await address(BAKERY).check();
  await rider.check();
  const cartBack = await atTheApi(page, /\/api\/v1\/cart\?/, 'GET', lose);
  connection.drop();
  await reviewIt.tap();
  await alert(bar, 'No connection.').waitFor();
  expect((await review.count()) === 0, 'a review although the cart could not be read');
  await cartBack();
  connection.back();
  await button(bar, 'Try again').tap();
  await review.waitFor();
  const goods = await words(reviewed);
  for (const said of [`1 × ${phone}`, `1 × ${TITLE}`, 'Made to order · about 5 days', `Your note to the shop: ${NOTE}`, "Delivery · The shop's rider"]) expect(goods.includes(said), `the review does not say "${said}": ${goods}`);
  await accessible(page, 'the review of an item that is made to order (en)');
  await shot(page, 'review-note');
  await collect.check();
  await review.waitFor({ state: 'detached' });
  const other = await context.newPage();
  await other.goto(`${BASE}/en/banned-items`);
  await done(caller(other)('POST', '/api/v1/auth/sign-out'), 'signing out');
  const back = main(page).getByRole('link', { name: 'Sign in', exact: true });
  await reviewIt.tap();
  await alert(bar, 'Please sign in again.').waitFor();
  expect((await back.count()) === 1 && (await notEmpty()) && (await review.count()) === 0, 'signed out in another tab: checkout does not lead back in');
  await accessible(page, 'checkout, signed out in another tab (en)');
  await shot(page, 'signed-out');
  await address(SCHOOL).check();
  await bar.getByRole('alert').waitFor({ state: 'detached' });
  await alert(main(page), 'Please sign in again.').waitFor();
  expect((await back.count()) === 1 && (await notEmpty()), 'signed out in another tab, with another address: checkout does not lead back in');
  await back.tap();
  await page.waitForURL(/\/en\/sign-in\?next=/);
  await signIn(page, BUYER);
  await page.waitForURL(`${BASE}/en/checkout`);
  await main(page).getByText(TITLE).first().waitFor();
  expect((await items()).length === 2, 'after signing in again the cart is not what it was');
  await address(BAKERY).check();
  await rider.waitFor();
  // The API answers for a sub-city that is switched off as for one that never
  // was: so it is asked for that one.
  const switchedOff = (route) => route.continue({ url: route.request().url().replace('zone=piassa', 'zone=switched_off') });
  const areaBack = await atTheApi(page, /\/api\/v1\/cart\?.*zone=piassa/, 'GET', switchedOff);
  await address(SCHOOL).check();
  await alert(main(page), `${BRAND} does not deliver to this address right now. Choose another address or add a new one.`).waitFor();
  expect(await noAgain(), 'an area that is switched off can be tried again');
  await accessible(page, 'checkout, for an area that is switched off (en)');
  await areaBack();
  await address(BAKERY).check();
  await rider.waitFor();
  console.log('4 checkout: no review of a cart that could not be read; signed out in another tab it says so and leads back in, and the cart is there; an area that is switched off is said in words');

  // 5. The shop's rider is there again; one open order; an empty cart.
  await done(call('DELETE', `/api/v1/cart/items/${belt.offer_id}`), 'the belt');
  await setRider(false);
  await page.goto(`${BASE}/en/checkout`);
  await address(BAKERY).check();
  await collect.waitFor();
  expect((await collect.isChecked()) && (await rider.count()) === 0, 'a rider the shop does not send');
  await setRider(true);
  await reviewIt.tap();
  await review.waitFor();
  // What is picked up is no delivery (D-187).
  expect((await words(reviewed)).includes('Collect at the shop') && !(await words(reviewed)).includes('Delivery') && (await collect.isChecked()), `the review of what stood chosen: ${await words(reviewed)}`);
  const place = main(page).getByRole('button', { name: 'Place order' });
  await place.tap();
  await page.waitForURL(/\/en\/orders\/[0-9a-f-]{36}$/);
  await readOut(page, 'is placed.', 'after an order that went through at once');
  expect(!(await words(main(page))).includes('as you first sent it'), 'an order that went through at once is said to be as it was before something was changed');
  const orderUrl = page.url();
  const order = await done(call('GET', `/api/v1/me/orders/${orderUrl.split('/').at(-1)}?lang=en`), 'the order');
  const [part] = order.seller_orders;
  expect(part.delivery_method === 'shop_collection' && order.grand_total_santim === offer.price_santim, `reviewed as collected for ${birr(offer.price_santim)}, ordered by ${part.delivery_method} for ${birr(order.grand_total_santim)}`);
  // Three may be open at a time (D-215): two more, and the shop says no to them afterwards.
  const more = [];
  const goesTo = (await done(call('GET', '/api/v1/me/addresses'), 'the addresses')).find((one) => one.landmark === BAKERY).id;
  const deliveries = [{ store_slug: part.store_slug, method: 'shop_collection' }];
  for (const n of [1, 2]) {
    await put(offer.id, { quantity: 1 });
    const quote = await done(call('POST', '/api/v1/checkout/quote', { address_id: goesTo, deliveries }), 'the quote');
    more.push(await done(call('POST', '/api/v1/checkout', { address_id: goesTo, deliveries, payment_method: 'cash', expected_total_santim: quote.grand_total_santim, idempotency_key: `lost-and-changed-${Date.now()}-${n}` }), 'one more order'));
  }
  await put(offer.id, { quantity: 1 });
  await page.goto(`${BASE}/en/checkout`);
  await address(BAKERY).check();
  await rider.check();
  await reviewIt.tap();
  await review.waitFor();
  await place.tap();
  const most = alert(main(page), `Orders ${[order, ...more].map((one) => one.code).join(', ')} are still open. You can have at most 3 open orders at a time.`);
  await most.waitFor();
  expect(await main(page).locator(`[data-checkout-problem] a[href="/en/orders/${order.id}"]`).count() === 1, 'the refusal does not lead to the order that is open');
  for (const one of more) await done(shopCalls('POST', `/api/v1/seller/${sellerId}/orders/${one.seller_orders[0].id}/decline`, { reason: 'Only one is left (DEMO).' }), 'the shop says no');
  await main(page).getByLabel('telebirr').check();
  await most.waitFor({ state: 'detached' });
  expect((await words(reviewed)).includes('Payment: telebirr'), 'another payment takes the review away, although nothing was ordered');
  await rider.waitFor();
  await collect.check();
  await review.waitFor({ state: 'detached' });
  await reviewIt.tap();
  await review.waitFor();
  let giveUp;
  const given = new Promise((go) => { giveUp = go; });
  const orderBack = await atTheApi(page, /\/api\/v1\/checkout\?/, 'POST', async (route) => {
    await given;
    await lose(route);
  });
  connection.drop();
  await place.tap();
  await main(page).getByLabel('ETHQR').check();
  giveUp();
  await button(bar, 'Try again').waitFor();
  expect((await review.count()) === 0, 'another payment was chosen while the order was on its way, and the review of before stays');
  await orderBack();
  connection.back();
  await page.goto(`${BASE}/en/checkout`);
  await address(BAKERY).check();
  await rider.waitFor();
  await done(caller(other)('DELETE', '/api/v1/cart'), 'the cart, emptied in another tab');
  await reviewIt.tap();
  await readOut(page, 'Your cart is empty.', 'after "Review" with a cart that was emptied in another tab');
  await other.close();
  console.log(`5 ordered as it was reviewed (${order.code}, to be collected) although the rider was there again; a fourth order is refused, and the words go with another payment; one that is lost while another payment is chosen is reviewed again; an emptied cart is read out`);

  // 6. The shop, on a low phone and in two tabs.
  const theirOrder = `/seller/${sellerId}/orders/${part.id}`;
  const lowContext = await browser.newContext({ ...PHONE, viewport: { width: 360, height: 640 }, storageState: await shopContext.storageState() });
  const low = await lowContext.newPage();
  watch(low, 'shop');
  for (const [lang, name] of [['en', 'Accept the order'], ['am', 'ትዕዛዙን ተቀበል']]) {
    await low.goto(`${BASE}/${lang}${theirOrder}`);
    await inSight(low, button(low, name), `"${name}" on a phone 640 pixels high`);
    await shot(low, `accept-low-${lang}`);
  }
  const fee = await words(low.getByTestId('fee-before-accept'));
  await lowContext.close();
  const beside = await shopContext.newPage();
  watch(beside, 'shop');
  for (const tab of [shop, beside]) {
    await tab.goto(`${BASE}/en${theirOrder}`);
    await button(tab, 'Accept the order').waitFor();
  }
  await button(shop, 'Accept the order').tap();
  await readOut(shop, 'Done. Status now: Confirmed by the shop', 'after "Accept the order"');
  await button(beside, 'Accept the order').tap();
  await readOut(beside, 'The order had already moved on. This page now shows how it stands.', 'after "Accept the order" in a second tab');
  await button(beside, 'Mark as packed').waitFor();
  expect((await button(beside, 'Try again').count()) === 0 && (await button(beside, 'Accept the order').count()) === 0, 'the second tab still offers what is done');
  await accessible(beside, 'an order that had moved on (en)');
  await beside.close();
  console.log(`6 "Accept the order" on the first screen of a phone 640 pixels high, in both languages ("${fee}"); accepted in one tab, the other says so and goes on from there`);

  // 7. Away while an action is on its way.
  await put(offer.id, { quantity: 1 });
  await page.goto(orderUrl);
  let arrive;
  const arrived = new Promise((go) => { arrive = go; });
  const cancelBack = await atTheApi(page, /\/cancel$/, 'POST', async (route) => {
    await arrived;
    await route.continue();
  });
  await button(main(page), 'Cancel this part').tap();
  await button(main(page), 'Yes, cancel it').tap();
  await page.getByRole('banner').getByRole('link', { name: /^Cart \d/ }).tap();
  await page.waitForURL(`${BASE}/en/cart`);
  await number.waitFor();
  const rests = between(page, () => document.querySelector('main [data-quantity] input')?.readOnly, () => document.querySelector('main [data-quantity] input:not([readonly])'));
  arrive();
  const rested = await rests;
  expect(rested < 4_000, `on the next page nothing can be done for ${rested} ms after the answer that was meant for the old one`);
  await cancelBack();
  const { seller_orders: [ended] } = await done(call('GET', `/api/v1/me/orders/${order.id}?lang=en`), 'the order');
  expect(ended.status === 'cancelled', `the order that was cancelled on the way out is ${ended.status}`);
  await done(call('DELETE', '/api/v1/cart'), 'the cart');
  console.log(`7 cancelled on the way out of the page: done, and the next page takes a tap again after ${rested < 1_500 ? 'about a second' : `${rested} ms`}`);

  // 8. A guest's order, as it was first sent.
  const visitor = await browser.newContext({ ...PHONE, viewport: { width: 320, height: 800 } });
  const guest = await visitor.newPage();
  watch(guest, 'guest');
  await letters(guest, 2);
  await guest.goto(`${BASE}/en/checkout/guest`);
  await done(caller(guest)('PUT', `/api/v1/cart/items/${offer.id}`, { quantity: 1 }), 'the cart of a guest');
  await guest.goto(`${BASE}/en/checkout/guest`);
  await guest.locator('input[name=recipient]').fill(NAME);
  await guest.locator('input[name=phone]').fill(GUEST);
  await guest.locator('input[name=landmark]').fill(`${BAKERY}, ${LINK}`);
  const guestAreaBack = await atTheApi(guest, /\/api\/v1\/cart\?.*zone=piassa/, 'GET', switchedOff);
  await choosePlace(guest, areaIn('piassa').name_en);
  await alert(main(guest), `${BRAND} has taken this place off its list. Choose another one.`).waitFor();
  expect((await button(main(guest), 'Try again').count()) === 0, 'a guest can try an area again that is switched off');
  await guestAreaBack();
  await choosePlace(guest, areaIn('bole').name_en);
  const guestReview = main(guest).getByRole('heading', { name: '4. Review and place the order' });
  await main(guest).getByRole('button', { name: 'Review' }).tap();
  await guestReview.waitFor();
  const guestBack = await atTheApi(guest, /\/api\/v1\/checkout\/guest\?/, 'POST', loseAnswer);
  connection.drop();
  await main(guest).getByRole('button', { name: 'Place order' }).tap();
  await button(main(guest), 'Try again').waitFor();
  await guestBack();
  connection.back();
  await guest.locator('input[name=landmark]').fill(SCHOOL);
  await guestReview.waitFor({ state: 'detached' });
  await main(guest).getByRole('button', { name: 'Review' }).tap();
  const placed = main(guest).getByRole('heading', { name: new RegExp(String.raw`^Your order ${SHORT}-[A-Z0-9]{6} is placed\.$`) });
  await placed.waitFor();
  const asSent = await words(main(guest).locator('[data-as-first-sent]'));
  expect(asSent.includes('It was placed as you first sent it. What you changed after that is not in it.') && [NAME, GUEST.slice(1), BAKERY, LINK, 'Cash at the door'].every((said) => asSent.includes(said)) && !asSent.includes(SCHOOL), `a guest who changed the address after an answer was lost reads: ${asSent}`);
  await fits(guest, "a guest's order that is placed, at 320 pixels with letters twice as large");
  await accessible(guest, "a guest's order as it was first sent (en)");
  await shot(guest, 'guest-as-sent');
  const code = (await placed.innerText()).match(new RegExp(String.raw`${SHORT}-[A-Z0-9]{6}`))[0];
  const waiting = (await done(shopCalls('GET', `${own}/orders?status=placed&lang=en`), 'the orders')).filter(({ order_code }) => order_code === code);
  expect(waiting.length === 1, `the shop has the guest's order ${waiting.length} times`);
  await done(shopCalls('POST', `${own}/orders/${waiting[0].id}/decline`, { reason: 'Only a trial (DEMO).' }), 'declining');
  await visitor.close();
  // The one long word of a heading, on the same phone.
  const wideContext = await browser.newContext({ ...PHONE, viewport: { width: 320, height: 800 }, storageState: await context.storageState() });
  const large = await wideContext.newPage();
  await letters(large, 2);
  await large.goto(`${BASE}/en/account?show=messages`);
  await fits(large, 'the notifications, at 320 pixels with letters twice as large');
  await wideContext.close();
  console.log(`8 a guest's order ${code} whose answer was lost, and then another address: the page says how it was sent first, and fits a phone 320 pixels wide with letters twice as large`);

  // 9. A manager leaves.
  const teamContext = await browser.newContext(PHONE);
  const manager = await teamContext.newPage();
  watch(manager, 'manager');
  await manager.goto(`${BASE}/en/sign-in?next=/en/account?show=menu`);
  await signIn(manager, MANAGER);
  await manager.waitForURL(menu);
  await joinTeam(shopCalls, sellerId, caller(manager)); // by a link (D-127)
  await manager.goto(`${overview}/team`);
  const leave = button(main(manager), 'Leave the team');
  await leave.tap();
  await main(manager).getByText(`Leave the team of ${shopName}?`).waitFor();
  await accessible(manager, 'a manager, asked before leaving the team (en)');
  await shot(manager, 'leave-team');
  await button(main(manager), 'Stay in the team').tap();
  await until(manager, () => document.activeElement?.textContent === 'Leave the team', null, 'after "Stay in the team" the keyboard is not back on the button');
  await leave.tap();
  await button(main(manager), 'Yes, leave').tap();
  await manager.waitForURL(menu);
  await readOut(manager, `You have left the team of ${shopName}.`, 'after leaving the team');
  await fits(manager, 'the account after leaving a team');
  await accessible(manager, 'the account after leaving a team (en)');
  const { status: shut } = await caller(manager)('GET', `${own}/summary`);
  const { body: { sellers: shops } } = await caller(manager)('GET', '/api/v1/me');
  expect([403, 404].includes(shut) && same(shops, []), `after leaving, the shop's summary answers ${shut}, and the account names ${JSON.stringify(shops)}`);
  await teamContext.close();
  await done(shopCalls('POST', `${own}/listings/${belt.product_id}/end`), 'ending the listing');
  await setStock(shelf.on_hand);
  console.log('9 a manager leaves the team after a question, reads in the account that it is done, and the shop is closed to them');

  // The refusals the steps ask for: signed out (4: the price, then who is
  // there), a fourth open order and the price of an empty cart (5), an order
  // that had moved on (6), the price of a cart that an order whose answer was
  // lost has emptied (8), and a shop closed to whoever has left it (9).
  nothingElseWentWrong([['buyer', 401], ['buyer', 401], ['buyer', 409], ['buyer', 422], ['shop', 409], ['guest', 422], ['manager', 403]]);
  console.log('what is lost or changes on the way: all steps passed');
} finally {
  await browser.close();
}
