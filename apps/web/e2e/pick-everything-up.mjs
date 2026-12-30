// Everything is picked up at the shop (D-187), on a 360-pixel phone with a touch screen, in a real
// browser against a running API (8000) and web app (3000) filled by scripts/seed_demo.py (DEMO data):
//
//   MARKX_DEMO_TOTP_SECRET=... node e2e/pick-everything-up.mjs [screenshot-folder]
//
// 1. A guest with goods of two shops says that everything is picked up: no place is asked for any more,
//    a name and a number are enough, and no word on the way speaks of a delivery. What was typed of a
//    place stays, for whoever changes their mind.
// 2. While the page is open one shop's goods can only be brought: the page asks for the place again and
//    says why, and nothing is ordered.
// 3. The guest orders. The shop reads "The buyer picks it up", whom to expect once it has accepted, and
//    gets the code; the guest's page says where, and gives the code.
// 4. A new account without an address does the same; MarkX's staff, who call about a lost phone, are not
//    told to ask for a place. An account with an address finds its name and number there.
// 5. A part of the money comes back: the buyer's page and the guest's have the line for it in the sums.
//
// Everything in English and in Amharic, with the accessibility check. The stock that it takes is put
// back.
import { randomInt } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

import { accessible, BASE, caller, expect, fits, main, nothingElseWentWrong, PHONE, SHOPS, signIn, signInStaff, watch, weigh, weightOf } from './phone.mjs';
import { choosePlace } from './place.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const TOTP = process.env.MARKX_DEMO_TOTP_SECRET;
expect(TOTP, 'set MARKX_DEMO_TOTP_SECRET to the demo staff secret the seed printed');
const LANGS = ['am', 'en'];
const WORDS = Object.fromEntries(LANGS.map((lang) => [lang, JSON.parse(readFileSync(new URL(`../messages/${lang}.json`, import.meta.url), 'utf8'))]));
const { en } = WORDS;
const RUN = `${randomInt(1e6, 1e7)}`;
const put = (words, values) => words.replace(/\{(\w+)\}/g, (_, name) => values[name] ?? '');
const button = (part, name) => part.getByRole('button', { name, exact: true });
const plain = async (part) => (await part.innerText()).replace(/\s+/g, ' ');
const TWO = ['merkato-mobile', 'piassa-electronics'];
// Every word with which a page of the checkout speaks of a delivery.
const OF_A_DELIVERY = { en: /deliver|address|landmark|rider|neighbourhood/i, am: /ማድረ|ማድረሻ|አድራሻ|የሚደርስበት|ሞተረኛ|ሰፈር/ };

const shot = async (page, name, lang) => {
  if (!shots) return;
  await page.addStyleTag({ content: '.bottom-bar, .buy-bar { position: static !important; }' });
  for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
    await page.setViewportSize(size);
    await page.waitForTimeout(200);
    await page.screenshot({ path: `${shots}/pick-everything-up-${name}-${device}-${lang}.png`, fullPage: true });
  }
};
const at = (page, lang, path) => page.goto(`${BASE}/${lang}${path}`, { waitUntil: 'networkidle' });
const looks = async (page, name, lang) => {
  await accessible(page, `${name} (${lang})`);
  await fits(page, `${name} (${lang})`);
  await shot(page, name, lang);
};
/** The page in both languages: what it says, and what it must not say. */
const inBoth = async (page, path, name, says, never = () => []) => {
  for (const lang of LANGS) {
    await at(page, lang, path);
    const words = await plain(main(page));
    for (const part of says(WORDS[lang], lang)) expect(words.includes(part.replace(/\s+/g, ' ')), `${name} (${lang}) does not say "${part}": ${words.slice(0, 2500)}`);
    for (const part of never(WORDS[lang], lang)) expect(!words.includes(part), `${name} (${lang}) says "${part}"`);
    expect(!/\b(?:None|null|undefined)\b|, ,|: *,/.test(words), `${name} (${lang}) shows what is not there: ${words.slice(0, 2500)}`);
    await looks(page, name, lang);
  }
};
const done = async (answer, what) => {
  const { status, body } = await answer;
  expect(status >= 200 && status < 300, `${what}: ${status} ${JSON.stringify(body)}`);
  return body;
};

const browser = await chromium.launch();
/** What the shops had before, and get back. */
const back = [];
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
  const guest = await open('a guest');
  const asGuest = caller(guest);
  const listed = (await done(asGuest('GET', '/api/v1/catalog/products/tecno-spark-20/offers'), 'the offers')).offers;
  const offers = TWO.map((slug) => listed.find((one) => one.store_slug === slug && one.offers_shop_collection));
  expect(offers.every(Boolean), `the demo shops do not have it to be picked up: ${JSON.stringify(listed)}`);
  const shops = {};
  for (const [at, slug] of TWO.entries()) {
    const page = await open(slug, SHOPS[slug]);
    const id = (await done(caller(page)('GET', '/api/v1/me'), 'the shop')).sellers.find((one) => one.store_slug === slug).seller_id;
    const path = `/api/v1/seller/${id}/offers/${offers[at].id}`;
    const { on_hand } = await done(caller(page)('GET', path), 'the offer');
    // Enough for this journey, whatever the ones before it left.
    await done(caller(page)('PUT', `${path}/stock`, { on_hand: on_hand + 4 }), 'the stock');
    back.push(async () => done(caller(page)('PUT', `${path}/stock`, { on_hand }), 'the stock put back'));
    shops[slug] = { page, id, path, as: caller(page), offer: offers[at] };
  }
  const [merkato, piassa] = TWO.map((slug) => shops[slug]);
  const fill = async (call, ...some) => {
    for (const { offer } of some) await done(call('PUT', `/api/v1/cart/items/${offer.id}`, { quantity: 1 }), 'the cart');
  };
  await fill(asGuest, merkato, piassa);

  // 1. No place.
  const who = 'Hana the Demo Guest';
  const number = `091${RUN}`;
  const choice = (page, t, pickUp) => main(page).getByLabel(pickUp ? t.checkout.pickUp : t.checkout.bring, { exact: true });
  const review = (page, t) => button(main(page), t.checkout.review);
  /** The steps of the page, from its first heading to its last sum, without the words about who pays when. */
  const speaks = async (page, lang, name) => {
    const words = await plain(page.locator('[data-checkout]'));
    const said = words.replace(WORDS[lang].checkout.bring, '').match(OF_A_DELIVERY[lang]);
    expect(!said, `${name} (${lang}) speaks of a delivery: "${said?.[0]}" in ${words}`);
  };
  for (const lang of LANGS) {
    const t = WORDS[lang];
    await at(guest, lang, '/checkout/guest');
    await choice(guest, t, false).waitFor();
    expect(await choice(guest, t, false).isChecked() && (await plain(main(guest))).includes(t.guest.lead), 'to be brought is not what stands there first');
    await looks(guest, 'guest-choice', lang);
    // Each is large enough for a finger.
    for (const one of [true, false]) {
      const box = await main(guest).locator('label', { hasText: one ? t.checkout.pickUp : t.checkout.bring }).boundingBox();
      expect(box.height >= 44 && box.width >= 44, `a choice of ${box.width} × ${box.height} pixels`);
    }
    await guest.fill('input[name=recipient]', who);
    await guest.fill('input[name=phone]', number);
    await guest.fill('input[name=landmark]', 'Behind the demo church');
    // By keyboard, as a group of round buttons is used.
    await choice(guest, t, false).focus();
    await guest.keyboard.press('ArrowDown');
    expect(await choice(guest, t, true).isChecked(), 'the arrow key does not choose');
    for (const gone of ['input[name=landmark]', 'input[name=notes]', 'input[name=phone2]', '[data-place-finder]', '[data-place]']) expect(!(await main(guest).locator(gone).first().isVisible()), `${gone} is still asked for`);
    await main(guest).getByRole('heading', { name: t.checkout.pickUpStep1 }).waitFor();
    await main(guest).getByRole('heading', { name: t.checkout.pickUpStep2 }).waitFor();
    const words = await plain(main(guest));
    expect(words.includes(t.guest.pickUpLead) && !words.includes(t.guest.lead), 'the first sentence still asks for an address');
    for (const { offer } of [merkato, piassa]) {
      const part = main(guest).getByRole('group', { name: offer.store_name, exact: true });
      const text = await plain(part);
      expect(text.includes(t.checkout.method_shop_collection) && text.includes(lang === 'am' ? 'አዲስ አበባ' : 'Addis Ababa') && await part.getByRole('radio').count() === 1, `where ${offer.store_name} is: ${text}`);
    }
    await main(guest).getByText(t.checkout.pay_cash_shop, { exact: true }).waitFor();
    await speaks(guest, lang, 'the checkout');
    await looks(guest, 'guest-checkout', lang);
    // A change of mind: what was typed is there again, and nothing stands chosen that nobody chose.
    await choice(guest, t, false).check();
    expect(await main(guest).locator('input[name=landmark]').inputValue() === 'Behind the demo church', 'what was typed of the place is gone');
    await choice(guest, t, true).check();
  }
  await review(guest, en).tap();
  const last = main(guest).locator('section[aria-labelledby=guest-step4]');
  await last.getByText(en.checkout.grandTotal).waitFor();
  const reviewed = await plain(last);
  expect(reviewed.includes(`${en.checkout.pickUpBy}: ${who} · ${number}`), `the review does not say who comes: ${reviewed}`);
  await speaks(guest, 'en', 'the review');
  await looks(guest, 'guest-review', 'en');
  console.log('1 a guest picks up at two shops: a name and a number, no place, and no word of a delivery');

  // 2. It cannot be picked up any more.
  await choice(guest, en, false).check();
  await choice(guest, en, true).check();
  await review(guest, en).waitFor();
  const { delivers_by_seller_rider, delivers_by_partner_courier } = await done(merkato.as('GET', merkato.path), 'its ways');
  const again = () => done(merkato.as('PATCH', merkato.path, { offers_shop_collection: true, delivers_by_seller_rider, delivers_by_partner_courier }), 'picked up again');
  await done(merkato.as('PATCH', merkato.path, { offers_shop_collection: false, delivers_by_seller_rider: true }), 'only brought');
  back.push(again);
  await review(guest, en).tap();
  const why = main(guest).getByText(en.checkout.pickUpGone);
  await why.waitFor();
  expect(await why.evaluate((element) => element === document.activeElement), 'the reader is not taken to why');
  expect(await main(guest).locator('input[name=landmark]').isVisible() && await choice(guest, en, true).count() === 0 && await last.count() === 0, 'the page does not ask for the place again');
  await looks(guest, 'guest-not-any-more', 'en');
  await again();
  console.log('2 one shop only brings its goods meanwhile: the page asks for the place again, and says why');

  // 3. The order.
  await at(guest, 'en', '/checkout/guest');
  await guest.fill('input[name=recipient]', who);
  await guest.fill('input[name=phone]', number);
  await choice(guest, en, true).check();
  await review(guest, en).tap();
  await main(guest).getByRole('button', { name: en.checkout.place }).tap();
  const link = new URL(await main(guest).locator('[data-guest-link]').innerText());
  await looks(guest, 'guest-placed', 'en');
  const tracked = `${link.pathname.slice(3)}${link.search}`;
  const api = `/api/v1/track/${link.pathname.split('/').at(-1)}`;
  const partOf = async (call, path, shop) => (await done(call('GET', path), 'the order')).seller_orders.find((one) => one.store_slug === shop.offer.store_slug);
  const theirs = (shop) => partOf(asGuest, `${api}${link.search}`, shop);
  await inBoth(guest, tracked, 'guest-order', (t) => [t.status.placed, t.checkout.method_shop_collection], (t) => [t.orders.deliverTo, `${t.orders.deliveryFee} `]);
  /** The shop's side, up to the code. `buyers`: the part as its buyer has it. */
  const handsOver = async (shop, buyers, name) => {
    const { id } = await buyers();
    const page = `/seller/${shop.id}/orders/${id}`;
    if (name) {
      await inBoth(shop.page, page, `${name}-waits`, (t) => [t.seller.pickedUp], (t) => [t.seller.buyerArea.split('{')[0].trim(), t.orders.deliverTo, who]);
      await inBoth(shop.page, `/seller/${shop.id}/orders?tab=placed`, `${name}-list`, (t) => [t.seller.pickedUp]);
    }
    for (const step of ['confirm', 'ready']) await done(shop.as('POST', `/api/v1${page}/${step}`), step);
    if (name) await inBoth(shop.page, page, `${name}-packed`, (t) => [t.seller.pickedUp, put(t.seller.recipient, { name: who })], (t) => [t.seller.landmark.split('{')[0].trim()]);
    return { page, code: async () => (await buyers()).handover_code };
  };
  const first = await handsOver(merkato, () => theirs(merkato), 'shop');
  await inBoth(guest, tracked, 'guest-order-packed', (t) => [t.orders.pickUpTitle, t.orders.handoverTitle]);
  await done(merkato.as('POST', `/api/v1${first.page}/handover`, { code: await first.code() }), 'the code');
  await done(merkato.as('POST', `/api/v1${first.page}/payment`, { method: 'cash' }), 'the payment');
  const second = await handsOver(piassa, () => theirs(piassa));
  await done(piassa.as('POST', `/api/v1${second.page}/handover`, { code: await second.code() }), 'the code');
  await inBoth(merkato.page, `/seller/${merkato.id}/customers`, 'shop-customers', () => [who]);
  console.log('3 the shop reads that the buyer picks it up, and whom to expect; the guest where, and the code');

  // 4. With an account that has no address.
  const digits = `092${RUN}`;
  const buyer = await open('a new buyer', digits);
  const asBuyer = caller(buyer);
  await fill(asBuyer, merkato);
  const name = 'Dawit the Demo Buyer';
  for (const lang of LANGS) {
    const t = WORDS[lang];
    await at(buyer, lang, '/checkout');
    await choice(buyer, t, true).check();
    expect((await main(buyer).locator('input[name=who-phone]').inputValue()).endsWith(digits.slice(1)), 'the number of the account is not there');
    await buyer.fill('input[name=who]', name);
    await main(buyer).getByRole('heading', { name: t.checkout.pickUpStep2 }).waitFor();
    await speaks(buyer, lang, 'the checkout with an account');
    await looks(buyer, 'account-checkout', lang);
  }
  // A number that is none is named, and the way on stays.
  await buyer.fill('input[name=who-phone]', '12');
  await review(buyer, en).tap();
  await main(buyer).getByText(en.apiErrors.phone_invalid).waitFor();
  await buyer.fill('input[name=who-phone]', digits);
  await review(buyer, en).tap();
  await main(buyer).getByText(`${en.checkout.pickUpBy}: ${name} · ${digits}`).waitFor();
  await speaks(buyer, 'en', 'the review with an account');
  await looks(buyer, 'account-review', 'en');
  await main(buyer).getByRole('button', { name: en.checkout.place }).tap();
  await buyer.waitForURL(/\/en\/orders\/[0-9a-f-]{36}$/);
  const path = new URL(buyer.url()).pathname.slice(3);
  const own = () => partOf(asBuyer, `/api/v1/me${path}`, merkato);
  const { code } = await done(asBuyer('GET', `/api/v1/me${path}`), 'the order');
  await inBoth(buyer, path, 'account-order', (t) => [t.checkout.method_shop_collection], (t) => [t.orders.deliverTo, `${t.orders.deliveryFee} `]);
  const third = await handsOver(merkato, own);
  const staff = await (await browser.newContext(PHONE)).newPage();
  watch(staff, 'staff');
  await signInStaff(staff, TOTP);
  for (const lang of LANGS) {
    const { admin } = WORDS[lang];
    await at(staff, lang, `/admin/orders?code=${code}`);
    await main(staff).getByText(admin.phoneTitle).first().click();
    await main(staff).getByText(admin.phoneLeadPickUp).waitFor();
    expect(await main(staff).getByText(admin.phoneLead).count() === 0, 'staff are told to ask for a place');
    await looks(staff, 'staff-by-phone', lang);
  }
  await done(merkato.as('POST', `/api/v1${third.page}/handover`, { code: await third.code() }), 'the code');
  await done(merkato.as('POST', `/api/v1${third.page}/payment`, { method: 'cash' }), 'the payment');
  await inBoth(buyer, '/account?show=messages', 'account-messages', (t) => [put(t.notifications.order_delivered, { code })]);
  // Another buyer has an address: the name and the number stand there already.
  const known = await open('the demo buyer', '0911000950');
  const [home] = await done(caller(known)('GET', '/api/v1/me/addresses'), 'the addresses');
  const before = await done(caller(known)('GET', '/api/v1/cart'), 'the cart');
  await fill(caller(known), merkato);
  await at(known, 'en', '/checkout');
  await choice(known, en, true).check();
  expect(await main(known).locator('input[name=who]').inputValue() === home.recipient_name && await main(known).locator('input[name=who-phone]').inputValue() === home.phone, 'the name and the number of the address are not there');
  const heavy = [];
  for (const [page, to] of [[known, '/checkout'], [guest, '/checkout/guest']]) {
    if (page === guest) await fill(asGuest, merkato);
    heavy.push(await weigh(browser, await page.context().storageState(), `/am${to}`));
  }
  expect(heavy.every(({ all, script }) => all <= 210 && script <= 170), `over the page-weight budget:\n  ${heavy.map(weightOf).join('\n  ')}`);
  if (!before.groups.some(({ items }) => items.some(({ offer_id }) => offer_id === merkato.offer.id))) await done(caller(known)('DELETE', `/api/v1/cart/items/${merkato.offer.id}`), 'the cart as it was');
  console.log(`4 the same with an account, with an address and without; staff ask for no place. ${heavy.map(weightOf).join('; ')}`);

  // 5. A part of the money.
  const settles = async (call, mine, shops) => {
    const post = (to, body) => done(call('POST', `/api/v1${mine(to)}`, body), to);
    const reported = await post('problem', { problem_type: 'damaged', description: 'Demo: a scratch on the back.', wish: 'part_back' });
    await done(merkato.as('POST', `/api/v1${shops}/problem/answer`, { way: 'part_back', amount_santim: 123_00 }), "the shop's offer");
    await post('problem/answer', { yes: true, offer_number: 1 });
    await done(merkato.as('POST', `/api/v1${shops}/problem/done`, {}), 'paid back');
    await post('problem/done', { yes: true });
    return reported;
  };
  await settles(asBuyer, (to) => `/me${path}/seller-orders/${third.page.split('/').at(-1)}/${to}`, third.page);
  await settles(asGuest, (to) => `${api.replace('/api/v1', '')}/seller-orders/${first.page.split('/').at(-1)}/${to}${link.search}`, first.page);
  const line = (t, lang) => `${t.orders.givenBack} ${lang === 'am' ? '123 ብር' : 'ETB 123'}`;
  await inBoth(buyer, path, 'account-given-back', (t, lang) => [line(t, lang)]);
  await inBoth(guest, tracked, 'guest-given-back', (t, lang) => [line(t, lang)]);
  await inBoth(merkato.page, first.page, 'shop-given-back', (t, lang) => [put(t.settle.givenBack, { amount: lang === 'am' ? '123 ብር' : 'ETB 123' })]);
  console.log("5 what the shop gave back stands in the sums of the buyer's page and of the guest's, as on the shop's");
  // A number that is none was refused as the journey asked, and so were the goods that are only brought.
  nothingElseWentWrong([['a guest', 409], ['a new buyer', 422]]);
  console.log('all steps passed');
} finally {
  for (const one of back.reverse()) await one().catch((error) => console.error(String(error)));
  await browser.close();
}
