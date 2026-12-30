// The goods came, and they are wrong (D-176), on a 360-pixel phone with a touch screen, in a real browser
// against a running API (8000) and web app (3000) filled by scripts/seed_demo.py (DEMO data):
//
//   MARKX_DEMO_TOTP_SECRET=... node e2e/goods-that-are-wrong.mjs [screenshot-folder]
//
// 1. A buyer with an account marks what is wrong and says what they would like. The shop reads it above
//    everything else and offers a part of the money; an amount that is none is said on the page. The buyer
//    says yes; the shop says that it has paid it back; the buyer has it: the order is complete, and the fee
//    is on what the shop keeps.
// 2. A guest does the same on the page behind the order's link, with a photo. The shop does not agree;
//    staff find the problem in their list and decide for another piece, which the shop has to bring. The
//    guest says "not yet", staff see it again, and then it is there.
// 3. All the money goes back and the goods too: they are on sale again only when the shop says that they
//    are good. Meanwhile staff see it under "Between shop and buyer", with nothing to do.
//
// Everything in English and in Amharic, with the accessibility check.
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
const RUN = `${randomInt(1e7, 1e8)}`;
const put = (words, values) => words.replace(/\{(\w+)\}/g, (_, name) => values[name] ?? '');
const button = (part, name) => part.getByRole('button', { name, exact: true });
const problem = (page) => main(page).locator('[data-problem]');

/** On a phone and on a computer. */
const shot = async (page, name, lang) => {
  if (!shots) return;
  await page.addStyleTag({ content: '.bottom-bar { position: static !important; }' });
  for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
    await page.setViewportSize(size);
    await page.waitForTimeout(200);
    await page.screenshot({ path: `${shots}/goods-wrong-${name}-${device}-${lang}.png`, fullPage: true });
  }
};
const at = (page, lang, path) => page.goto(`${BASE}/${lang}${path}`, { waitUntil: 'networkidle' });
/** The page in both languages: what it says, the accessibility check, its width, and its picture. */
const inBoth = async (page, path, name, says) => {
  for (const lang of LANGS) {
    await at(page, lang, path);
    const words = await main(page).innerText();
    for (const part of says(WORDS[lang])) expect(words.includes(part), `${name} (${lang}) does not say "${part}": ${words.slice(0, 1500)}`);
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
  const guest = await open('the guest');
  const { store, offers } = await findOffers(caller(guest), (own) => own.slice(0, 1));
  const owner = await open('the shop', SHOPS[store], '/en/seller');
  const asShop = caller(owner);
  const shopId = (await done(asShop('GET', '/api/v1/me'), 'the shop')).sellers.find((one) => one.store_slug === store).seller_id;
  const area = (await done(caller(guest)('GET', '/api/v1/delivery/zones'), 'the areas')).find((zone) => zone.areas.length).areas[0];
  // Enough of it for every order here, and for another piece; put back at the end.
  const shelf = async () => (await done(asShop('GET', `/api/v1/seller/${shopId}/offers`), 'the stock')).find((one) => one.id === offers[0].id);
  const before = (await shelf()).available;
  await done(asShop('PUT', `/api/v1/seller/${shopId}/offers/${offers[0].id}/stock`, { on_hand: 40 }), 'the stock');
  const deliveries = [{ store_slug: store, method: 'seller_rider' }];

  /** From the yes of the shop to the goods in the buyer's hands. */
  const handedOver = async (partId, code) => {
    const order = `/api/v1/seller/${shopId}/orders/${partId}`;
    for (const [step, body] of [['confirm', {}], ['ready', {}], ['dispatch', { rider_name: 'Demo Rider', rider_phone: null }]]) await done(asShop('POST', `${order}/${step}`, body), step);
    await done(asShop('POST', `${order}/handover`, { code: await code() }), 'the goods');
  };
  const stock = async () => (await shelf()).on_hand;
  const buyers = async (who) => {
    const page = await open(who, `0913${String(randomInt(1e6)).padStart(6, '0')}`);
    const asks = caller(page);
    await done(asks('POST', '/api/v1/me/addresses', { recipient_name: `${who} (DEMO)`, phone: '0911445566', delivery_area_id: area.id, landmark: 'Behind the demo mall' }), 'the address');
    const address = (await done(asks('GET', '/api/v1/me/addresses'), 'the addresses'))[0].id;
    await done(asks('PUT', `/api/v1/cart/items/${offers[0].id}`, { quantity: 2 }), 'the cart');
    const quote = await done(asks('POST', '/api/v1/checkout/quote', { address_id: address, deliveries }), 'the quote');
    const order = await done(asks('POST', '/api/v1/checkout', { address_id: address, deliveries, payment_method: 'cash', expected_total_santim: quote.grand_total_santim, idempotency_key: `journey-goods-${randomBytes(9).toString('hex')}` }), 'the order');
    const mine = async () => (await done(asks('GET', `/api/v1/me/orders/${order.id}`), 'the order')).seller_orders[0];
    await handedOver(order.seller_orders[0].id, async () => (await mine()).handover_code);
    return { page, order, mine, part: order.seller_orders[0].id, path: `/orders/${order.id}` };
  };
  const s = en.settle;
  /** The form, as the buyer fills it in; one of the two pieces is wrong. */
  const reports = async (page, type, words, wish) => {
    await button(main(page), en.orders.problem).tap();
    const form = main(page).locator('[data-report-problem]');
    await form.getByLabel(s.howMany).selectOption('1');
    await form.locator('select[name=type]').selectOption(type);
    await form.getByLabel(en.orders.problemDescription).fill(words);
    await form.getByLabel(wish, { exact: true }).check();
    await button(form, en.orders.problemSend).tap();
    await problem(page).getByText(words).waitFor();
    await page.waitForLoadState('networkidle');
  };
  /** The shop's answer, on its page of the order. */
  const offersThis = async (part, way, fill = null) => {
    await at(owner, 'en', `/seller/${shopId}/orders/${part}`);
    const form = main(owner).locator('[data-shop-answer]');
    await form.getByLabel(way).check();
    if (fill) await fill(form);
    await button(form, s.offerSend).tap();
    await main(owner).getByText(s.offerSent).waitFor();
    await owner.waitForLoadState('networkidle');
  };

  // 1. With an account: a part of the money.
  const first = await buyers('Abebe');
  await at(first.page, 'en', first.path);
  for (const lang of LANGS) {
    await at(first.page, lang, first.path);
    await button(main(first.page), WORDS[lang].orders.problem).tap();
    await main(first.page).locator('[data-report-problem]').waitFor();
    await accessible(first.page, `"Report a problem", the form (${lang})`);
    await fits(first.page, `"Report a problem", the form (${lang})`);
    await shot(first.page, 'form', lang);
    // It begins at its first question, and says who decides about a fake.
    const form = main(first.page).locator('[data-report-problem]');
    await until(first.page, () => document.querySelector('[data-report-problem]').querySelector('input, select, textarea') === document.activeElement, null, 'the form does not begin at its first question');
    await form.locator('select[name=type]').selectOption('suspected_fake');
    await form.getByText(WORDS[lang].settle.reportStaff).waitFor();
  }
  await at(first.page, 'en', first.path);
  await reports(first.page, 'damaged', 'Demo: a crack along the top edge.', s.wish_part_back);
  await inBoth(first.page, first.path, 'reported', (w) => [w.problemType.damaged, put(w.settle.wished, { wish: w.settle.wish_part_back }), w.settle.money]);
  const shopsPage = `/seller/${shopId}/orders/${first.part}`;
  await inBoth(owner, shopsPage, 'shop-answers', (w) => [w.seller.problemTitle, w.settle.shopTitle, put(w.settle.buyerWishes, { wish: w.settle.wish_part_back }), w.settle.offerPiece, w.settle.offerPart, w.settle.offerNone]);
  await at(owner, 'en', shopsPage);
  const answer = main(owner).locator('[data-shop-answer]');
  await answer.getByLabel(s.offerPart).check();
  await answer.getByLabel(s.offerPartHow).fill('99999999');
  await button(answer, s.offerSend).tap();
  await main(owner).getByText(s.badPart).waitFor();
  await answer.getByLabel(s.offerPartHow).fill('500');
  await answer.getByLabel(s.offerWords).fill('Demo: for the crack.');
  await button(answer, s.offerSend).tap();
  await main(owner).getByText(s.offerSent).waitFor();
  await owner.waitForFunction((words) => document.activeElement?.textContent === words, s.offerSent);
  await inBoth(owner, shopsPage, 'shop-waits', (w) => ['500', w.settle.shopChange]);
  await inBoth(first.page, first.path, 'offer', (w) => ['500', 'Demo: for the crack.', ...w.settle.offerAsk.split('{date}').map((piece) => piece.trim()), w.settle.yes, w.settle.no]);
  await button(problem(first.page), s.yes).tap();
  await main(first.page).getByText(s.saidYes).waitFor();
  await first.page.waitForFunction((words) => document.activeElement?.textContent === words, s.saidYes);
  await inBoth(owner, shopsPage, 'shop-does', (w) => [w.settle.payDirectly, w.settle.paidBack]);
  await button(main(owner), s.paidBack).tap();
  await main(owner).getByText(s.saidDone).waitFor();
  await inBoth(first.page, first.path, 'is-it-there', (w) => [w.settle.isItThere, w.settle.itIsThere, w.settle.notYet]);
  await button(problem(first.page), s.itIsThere).tap();
  await main(first.page).getByText(s.ended).waitFor();
  await inBoth(first.page, first.path, 'ended', (w) => ['500', w.status.completed]);
  await inBoth(owner, shopsPage, 'shop-ended', (w) => [put(w.settle.givenBack, { amount: '' }).trim().slice(0, 5)]);
  const { fee_santim: fee, items_total_santim: goods, fee_rate_bps: rate } = await done(asShop('GET', `/api/v1/seller/${shopId}/orders/${first.part}`), 'the order');
  expect(fee === 0 || fee === Math.round((goods - 50_000) * rate / 10_000), `the fee is ${fee} on ${goods} less 500 birr`);
  console.log('1 with an account: what is wrong, a part of the money, yes, paid back, and it is there; the fee is on what the shop keeps; English and Amharic');

  // 2. A guest, and staff.
  const asGuest = caller(guest);
  await done(asGuest('PUT', `/api/v1/cart/items/${offers[0].id}`, { quantity: 2 }), 'the cart');
  const details = { recipient_name: `Demo Guest ${RUN}`, phone: `0911${RUN.slice(0, 6)}`, delivery_area_id: area.id, landmark: 'Behind the demo mall', driver_notes: null };
  const quote = await done(asGuest('POST', '/api/v1/checkout/guest/quote?lang=en', { guest: details, deliveries }), 'the quote');
  const placed = await done(asGuest('POST', '/api/v1/checkout/guest?lang=en', { guest: details, deliveries, payment_method: 'cash', expected_total_santim: quote.grand_total_santim, idempotency_key: `journey-goods-${randomBytes(9).toString('hex')}` }), 'the order');
  const theirs = async () => (await done(asGuest('GET', placed.tracking_path), 'the order')).seller_orders[0];
  const track = placed.tracking_path.replace('/api/v1', '');
  const { id: guestPart } = await theirs();
  await handedOver(guestPart, async () => (await theirs()).handover_code);
  await at(guest, 'en', track);
  await reports(guest, 'wrong_item', 'Demo: it is another colour.', s.wish_another_piece);
  await guest.locator('input[type=file]').setInputFiles({ name: 'demo.png', mimeType: 'image/png', buffer: await main(guest).screenshot() });
  await button(problem(guest), en.orders.problemPhotoSend).tap();
  await main(guest).getByText(en.orders.problemPhotoSent).waitFor();
  await until(guest, () => [...document.querySelectorAll('[data-problem] img')].some((one) => one.naturalWidth > 0 || one.loading === 'lazy'), null, 'the photo of a guest does not show');
  const photo = await problem(guest).locator('li a[target=_blank]').first().getAttribute('href');
  expect((await guest.request.get(`${BASE}${photo}`)).headers()['content-type'] === 'image/webp', 'the photo of a guest does not open');
  await inBoth(guest, track, 'guest', (w) => [w.problemType.wrong_item, put(w.settle.wished, { wish: w.settle.wish_another_piece })]);
  await offersThis(guestPart, s.offerNone, (form) => form.getByLabel(s.offerWordsNone).fill('Demo: it is the colour on the page.'));
  await inBoth(guest, track, 'guest-not-agreed', (w) => [w.settle.why_disagrees, 'Demo: it is the colour on the page.']);

  const staff = await (await browser.newContext(PHONE)).newPage();
  watch(staff, 'staff');
  await staff.goto(`${BASE}/en/admin/sign-in`);
  await staff.fill('input[name=phone]', '0911000900');
  await staff.fill('input[name=password]', process.env.MARKX_DEMO_STAFF_PASSWORD || 'demo-only-staff-password-1');
  await staff.fill('input[name=totp]', await unusedCode(TOTP));
  await button(staff, 'Sign in').tap();
  await staff.waitForURL(/\/en\/admin(?!\/sign-in)/);
  await inBoth(staff, '/admin/problems', 'staff-list', (w) => [placed.order_code, w.settle.why_disagrees, w.admin.problemsBetween]);
  const desk = `/admin/orders?code=${placed.order_code}`;
  for (const lang of LANGS) {
    const { admin: a } = WORDS[lang];
    await at(staff, lang, desk);
    await main(staff).getByLabel(a.decisionPart).check();
    await main(staff).getByLabel(a.partHowMuch).waitFor();
    await accessible(staff, `staff decide (${lang})`);
    await fits(staff, `staff decide (${lang})`);
    await shot(staff, 'staff-decides', lang);
  }
  // To the cent, and a decimal comma is no thousand (D-177). Until it has happened staff can decide again.
  await main(staff).getByLabel(en.admin.decisionPart).check();
  await main(staff).getByLabel(en.admin.partHowMuch).fill('100,50');
  await main(staff).getByLabel(en.admin.happenedNo).check();
  await main(staff).getByLabel(en.admin.reason, { exact: true }).fill('Demo: for the way here.');
  await button(main(staff), en.admin.decide).tap();
  await main(staff).getByText('ETB 100.50 back').first().waitFor();
  await at(staff, 'en', desk);
  await main(staff).getByLabel(en.admin.decisionPiece).check();
  await main(staff).getByLabel(en.admin.happenedNo).check();
  await main(staff).getByLabel(en.admin.reason, { exact: true }).fill('Demo: the page shows the other colour.');
  await button(main(staff), en.admin.decide).tap();
  await main(staff).getByText(put(s.decided, { offer: s.way_another_piece })).waitFor();
  await main(staff).getByText(put(en.admin.problemShopAnswer, { answer: s.offerNone })).waitFor();
  await main(staff).getByText('Demo: it is the colour on the page.').waitFor();
  const guestsShop = `/seller/${shopId}/orders/${guestPart}`;
  const doneThere = async () => {
    await at(owner, 'en', guestsShop);
    await button(main(owner), s.pieceThere).tap();
    await main(owner).getByText(s.saidDone).waitFor();
  };
  await doneThere();
  await at(guest, 'en', track);
  await button(problem(guest), s.notYet).tap();
  await main(guest).getByText(s.saidNotYet).waitFor();
  await at(staff, 'en', '/admin/problems');
  await main(staff).getByText(s.why_buyer_says_not).first().waitFor();
  await inBoth(guest, track, 'guest-late', (w) => [w.settle.why_buyer_says_not, w.settle.thereAlready]);
  await button(problem(guest), s.thereAlready).tap();
  await main(guest).getByText(s.ended).waitFor();
  expect((await theirs()).status === 'completed', 'the order of the guest is not complete');
  console.log('2 a guest, by the link of the order: the shop does not agree, staff decide for another piece, "not yet", and then it is there; English and Amharic');

  // 3. All of it goes back, and the goods too.
  const third = await buyers('Sara');
  await at(third.page, 'en', third.path);
  await reports(third.page, 'does_not_fit', 'Demo: it does not fit my charger.', s.wish_all_back);
  const { total_santim: total } = await third.mine();
  await offersThis(third.part, `All the money back: ETB ${(total / 100).toLocaleString('en')}`, (form) => form.getByLabel(s.offerGoodsBack).check());
  await inBoth(staff, '/admin/problems?show=between', 'staff-between', (w) => [third.order.code, w.admin.problemsBetweenLead, w.admin.problemStage_buyer]);
  await at(third.page, 'en', third.path);
  await main(third.page).getByText(s.andGoodsBack).waitFor();
  await button(problem(third.page), s.no).tap();
  await problem(third.page).getByLabel(s.noWords).waitFor();
  await accessible(third.page, 'a no with a word (en)');
  await button(problem(third.page), s.back).tap();
  await button(problem(third.page), s.yes).tap();
  await main(third.page).getByText(s.saidYes).waitFor();
  // The money is there before the shop says so.
  await third.page.waitForLoadState('networkidle');
  await button(problem(third.page), s.thereAlready).tap();
  await main(third.page).getByText(s.ended).waitFor();
  const left = await stock();
  await inBoth(owner, `/seller/${shopId}/orders/${third.part}`, 'shop-goods-back', (w) => [w.settle.goodsTitle, w.settle.goodsGood, w.settle.goodsNone]);
  await at(owner, 'en', `/seller/${shopId}/orders/${third.part}`);
  await main(owner).locator('[data-goods-back]').getByRole('checkbox').first().check();
  await button(main(owner), s.goodsGood).tap();
  await main(owner).getByText(s.goodsSaid).waitFor();
  expect(await stock() === left + 2, `the stock is ${await stock()}, and was ${left} before two came back`);
  expect((await third.mine()).status === 'refunded', 'the order is not refunded');
  console.log('3 all the money and the goods go back; they are on sale again when the shop says that they are good; English and Amharic');
  // As many are free as before: what the last order of these still holds is beside them.
  const { on_hand, available } = await shelf();
  await done(asShop('PUT', `/api/v1/seller/${shopId}/offers/${offers[0].id}/stock`, { on_hand: before + on_hand - available }), 'the stock as it was');
  expect((await shelf()).available === before, 'the stock is not as it was');
  nothingElseWentWrong([]);
  console.log('goods that are wrong: all steps passed');
} finally {
  await browser.close();
}
