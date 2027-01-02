// Everybody in Ethiopia opens a shop, and everybody buys (D-180), on a 360-pixel phone with a touch
// screen, in a real browser against a running API (8000) and web app (3000) filled by
// scripts/seed_demo.py (DEMO data):
//
//   MARKX_DEMO_TOTP_SECRET=... node e2e/all-of-ethiopia.mjs [screenshot-folder]
//
// 1. Without a script: where the goods should go is found by typing, and every card then says what
//    comes there; nobody is asked before they may look around.
// 2. A shop in Bahir Dar applies, is seen in a video call, says where it sends and for how much, and
//    is told so when a price is too high; its page says how it was seen.
// 3. Somebody in Mekelle, with a second phone number, reads the price and the days on the card, on the
//    product, in the cart and at the checkout. The shop asks more in that minute: nobody orders at a
//    sum that they did not read. Cash is not offered for a bus.
// 4. The shop writes with whom it goes, a number and the day; the buyer reads it and is told, sees where
//    to pay, looks at the goods, and tells the shop the code by phone.
// 5. A guest in a town that is not on the list orders too; staff see its name and put it on the list,
//    find the order whose delivery costs more than the goods, and set the highest price.
// 6. The shops of Addis Ababa, which said nothing, sell as before; there "Not sent to" is said elsewhere.
//
// Everything in English and in Amharic, with the accessibility check.
import { spawnSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { createRequire } from 'node:module';

import { accessible, BASE, birr, caller, expect, fits, main, nothingElseWentWrong, PHONE, proveStaff, signIn, signInStaff, watch } from './phone.mjs';
import { choosePlace } from './place.mjs';
import { BRAND, SHORT, messages } from './name.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const TOTP = process.env.MARKX_DEMO_TOTP_SECRET;
expect(TOTP, 'set MARKX_DEMO_TOTP_SECRET to the demo staff secret the seed printed');
const LANGS = ['am', 'en'];
const WORDS = Object.fromEntries(LANGS.map((lang) => [lang, messages(lang)]));
const { en } = WORDS;
const RUN = `${randomInt(1e7, 1e8)}`;
const TOWN = `Melka Demo ${RUN.slice(0, 4)}`; // on no list
const put = (words, values) => words.replace(/\{(\w+)\}/g, (_, name) => values[name] ?? '');
const button = (part, name) => part.getByRole('button', { name, exact: true });
const line = (page) => page.locator('[data-deliver-to]');
const inDays = (days) => new Date(Date.now() + (3 + days * 24) * 3_600_000).toISOString().slice(0, 10); // Ethiopia's day

const shot = async (page, name, lang) => {
  if (!shots) return;
  await page.addStyleTag({ content: '.bottom-bar, .buy-bar { position: static !important; }' });
  for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
    await page.setViewportSize(size);
    await page.waitForTimeout(200);
    await page.screenshot({ path: `${shots}/ethiopia-${name}-${device}-${lang}.png`, fullPage: true });
  }
};
/** The same page in Amharic, where the way itself is walked in English: only for the pictures. */
const alsoAmharic = async (work) => {
  if (shots) await work(WORDS.am);
};
const at = (page, lang, path) => page.goto(`${BASE}/${lang}${path}`, { waitUntil: 'networkidle' });
const inBoth = async (page, path, name, says, before = null) => {
  for (const lang of LANGS) {
    await at(page, lang, path);
    if (before) await before(page, WORDS[lang], lang);
    const words = (await main(page).innerText()).replace(/\s+/g, ' ');
    for (const part of says(WORDS[lang], lang)) expect(words.includes(part), `${name} (${lang}) does not say "${part}": ${words.slice(0, 2500)}`);
    await accessible(page, `${name} (${lang})`);
    await fits(page, `${name} (${lang})`);
    await shot(page, name, lang);
  }
};
/** Where the keyboard is: a press whose button goes away takes it along. */
const keyboardAt = async (page, wanted, when) => {
  await page.waitForFunction((words) => (document.activeElement?.tagName === words || document.activeElement?.textContent === words || document.activeElement?.getAttribute('type') === words), wanted, { timeout: 5_000 })
    .catch(async () => { throw new Error(`${when}, the keyboard is at ${await page.evaluate(() => document.activeElement?.outerHTML.slice(0, 120))}`); });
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

  // 1. Without a script, and in no hurry: nobody is asked anything first.
  const plain = await (await browser.newContext({ ...PHONE, javaScriptEnabled: false })).newPage();
  for (const [lang, typed, name] of [['en', 'awasa', 'Hawassa'], ['am', 'ሃዋ', 'ሀዋሳ']]) {
    const t = WORDS[lang];
    await plain.goto(`${BASE}/${lang}/search`);
    expect(await main(plain).locator('a[href*="/p/"]').count() > 0, 'nobody sees a product before they have said a place');
    await plain.getByRole('link', { name: t.town.ask }).first().click();
    await main(plain).locator('input[name=q]').fill(typed);
    await button(main(plain), t.town.search).click();
    await main(plain).locator('li button', { hasText: name }).first().click();
    await plain.waitForURL(`${BASE}/${lang}/search`);
    expect((await line(plain).innerText()).includes(`${t.town.deliverTo} ${name}`), `without a script the place is not remembered: ${await line(plain).innerText()}`);
    // The demo shops stand in Addis Ababa and say nothing: nothing of theirs comes here, and it is said.
    expect(await main(plain).getByText(put(t.card.noDelivery, { place: name })).count() > 0, 'no card says that it is not sent there');
    await plain.context().clearCookies();
  }
  const visitor = await open('a visitor');
  await inBoth(visitor, '/deliver-to', 'deliver-to', (t) => [t.town.ask, t.town.lead], async (page, t, lang) => {
    await page.getByLabel(t.town.field).fill(lang === 'am' ? 'ባህር' : 'bahir');
    await main(page).locator('li button').first().waitFor();
  });
  // A town that is not on the list.
  await alsoAmharic(async (t) => {
    await at(visitor, 'am', '/deliver-to?next=/am/search');
    await visitor.getByLabel(t.town.field).fill('መልካ ማሳያ');
    await button(main(visitor), t.town.notThere).tap();
    await shot(visitor, 'not-on-the-list', 'am');
  });
  await at(visitor, 'en', '/deliver-to?next=/en/search');
  await visitor.getByLabel(en.town.field).fill(TOWN);
  await main(visitor).getByText(en.town.none).waitFor();
  await button(main(visitor), en.town.notThere).tap();
  await keyboardAt(visitor, 'SELECT', 'after "My town is not on the list"');
  await main(visitor).locator('[data-place-finder] select').selectOption({ label: 'Oromia' });
  await accessible(visitor, 'a town that is not on the list (en)');
  await shot(visitor, 'not-on-the-list', 'en');
  await button(main(visitor), en.town.use).tap();
  await visitor.waitForURL(`${BASE}/en/search`);
  await line(visitor).getByText(TOWN).waitFor();
  console.log('1 also without a script a place is found by typing, in both languages; a town that is not on the list gets its name; nobody is asked first');

  // 2. A shop in Bahir Dar.
  const digits = `09${RUN}`;
  const owner = await open('the shop', digits, '/en/seller');
  const s = en.seller;
  for (const [field, value] of Object.entries({ legal_name: 'Tana Weaving PLC (DEMO)', trade_name: `Tana Weaving ${RUN}`, tin: `00${RUN}`, licence_number: `BD/14/${RUN}`, contact_phone: digits, shop_address: 'Beside the lake market, shop 4 (demo)' })) await main(owner).locator(`[name=${field}]`).fill(value);
  await choosePlace(main(owner), 'Bahir Dar');
  await accessible(owner, 'the application, with a town (en)');
  await shot(owner, 'application', 'en');
  // The phone keeps what was typed, also in the other language.
  await alsoAmharic(async () => {
    await at(owner, 'am', '/seller');
    await main(owner).locator('[data-place-chosen]').waitFor();
    await shot(owner, 'application', 'am');
    await at(owner, 'en', '/seller');
    await main(owner).locator('[data-place-chosen]').waitFor();
  });
  await button(main(owner), s.applySend).tap();
  await owner.waitForURL(/\/en\/seller\/[0-9a-f-]{36}$/);
  const id = new URL(owner.url()).pathname.split('/').at(-1);
  const asShop = caller(owner);
  const paper = { name: 'paper.png', mimeType: 'image/png', buffer: await owner.screenshot() };
  for (const type of ['owner_id', 'business_licence', 'tin_certificate', 'shop_photo']) {
    await main(owner).locator(`input[type=file][name=${type}]`).setInputFiles(paper);
    await main(owner).locator('[data-box=sent]', { has: owner.locator(`input[name=${type}]`) }).waitFor();
  }
  await done(asShop('PUT', `/api/v1/seller/${id}/payout-account`, { kind: 'bank', provider_name: 'Demo Bank', account_name: 'Tana Weaving PLC (DEMO)', account_number: `1000${RUN}` }), 'the account');
  await done(asShop('PUT', `/api/v1/seller/${id}/buyer-payment-account`, { kind: 'telebirr', account_name: 'Tana Weaving (DEMO)', account_number: digits }), 'where buyers pay');
  await owner.reload();
  await button(main(owner), s.submit).tap();
  await main(owner).getByText(en.applying.nextTitle).waitFor();
  // Staff check the papers, and see the shop in a video call.
  const staff = await (await browser.newContext({ ...PHONE })).newPage();
  watch(staff, 'staff');
  await signInStaff(staff, TOTP);
  const asStaff = caller(staff);
  // Somebody of the staff buys nothing with this account: the checkout says so, with the way out (D-215).
  await staff.goto(`${BASE}/en/checkout`);
  await main(staff).getByRole('heading', { name: en.orders.staffOnly }).waitFor();
  await main(staff).getByRole('link', { name: en.auth.signOut, exact: true }).tap();
  await staff.waitForURL(`${BASE}/en/sign-in`);
  await button(main(staff), en.auth.signOut).waitFor();
  for (const one of (await done(asStaff('GET', `/api/v1/admin/sellers/${id}`), 'the application')).documents) await done(asStaff('POST', `/api/v1/admin/sellers/${id}/documents/${one.id}/review`, { decision: 'accepted' }), 'a paper');
  await inBoth(staff, `/admin/sellers/${id}`, 'staff-application', (t, lang) => [lang === 'am' ? 'ባሕር ዳር' : 'Bahir Dar', t.admin.seenHow, t.admin.seenCall]);
  await staff.getByLabel(en.admin.seenCall).first().check();
  await staff.locator('input[name=payout]').check();
  await button(main(staff), en.admin.approve).tap();
  await main(staff).getByText('Shop seen in a video call').first().waitFor();
  const slug = (await done(asShop('GET', '/api/v1/me'), 'the shop')).sellers.find((one) => one.seller_id === id).store_slug;
  // Where it sends. It is told what to do first; a price that is too high is refused in words.
  await at(owner, 'en', `/seller/${id}`);
  await main(owner).getByRole('link', { name: en.firstSteps.delivery }).first().tap();
  await owner.waitForURL(`${BASE}/en/seller/${id}/delivery`);
  const w = en.sending;
  await main(owner).getByLabel(w.ownShop).check();
  const [near, far] = [main(owner).locator('fieldset').first(), main(owner).locator('fieldset').filter({ hasText: w.otherTitle }).first()];
  await near.getByLabel(w.price).fill('60');
  await near.getByLabel(w.days).fill('1');
  await far.getByLabel(w.otherAll).check();
  await far.getByLabel(w.price).fill('3000.05');
  await far.getByLabel(w.days).fill('4');
  await button(main(owner), w.save).tap();
  await main(owner).getByText('This delivery price is too high. It may be at most ETB 3,000.').waitFor();
  await far.getByLabel(w.price).fill('250');
  // What was said of the price goes, and everything below it moves up: a tap in that moment lands beside its button.
  await main(owner).getByText('This delivery price is too high.').waitFor({ state: 'detached' });
  await main(owner).locator('[data-birr-problem]').waitFor({ state: 'detached' });
  await button(main(owner), w.addTown).tap();
  await main(owner).getByLabel(en.town.townField).fill('mekel');
  await main(owner).locator('[data-place-finder] li button', { hasText: 'Mekelle' }).tap();
  const mekelle = main(owner).locator('[data-place=mekelle]');
  await mekelle.getByLabel(w.price).fill('320.50');
  await mekelle.getByLabel(w.days).fill('5');
  await button(main(owner), w.save).tap();
  await main(owner).getByText(w.saved).waitFor();
  // It stays when the page has been read again, and what buyers read is new.
  await main(owner).locator('section[aria-labelledby=now]').getByText(birr(32_050)).waitFor();
  await owner.waitForTimeout(1_500);
  expect(await main(owner).getByText(w.saved).isVisible(), '"Saved" goes away before anybody has read it');
  await inBoth(owner, `/seller/${id}/delivery`, 'shop-delivery', (t, lang) => [t.sending.title, lang === 'am' ? 'መቀሌ' : 'Mekelle']);
  // One thing to sell, and one that costs less than its way.
  const all = (nodes) => nodes.flatMap((node) => [node, ...all(node.children ?? [])]);
  const category = all(await done(asShop('GET', '/api/v1/catalog/categories'), 'the categories')).find((one) => one.slug === 'handmade-and-crafts').id;
  // Drawn here: a woven scarf with coloured bands, and a cup of clay.
  const drawn = async (inside) => {
    const board = await browser.newPage({ viewport: { width: 640, height: 640 } });
    await board.setContent(`<body style="margin:0;background:#f4f1ea"><svg viewBox="0 0 640 640" width="640" height="640">${inside}</svg></body>`);
    const picture = await board.screenshot();
    await board.close();
    return picture;
  };
  const bands = ['#0f6b4a', '#d9a321', '#b3402e', '#1d3f72'].map((colour, at) => [150, 440].map((y) => `<rect x="170" y="${y + at * 15}" width="300" height="9" fill="${colour}"/>`).join('')).join('');
  const scarfPhoto = await drawn(`<rect x="170" y="70" width="300" height="500" rx="6" fill="#fdfcf8" stroke="#ddd6c6" stroke-width="3"/>${bands}${Array.from({ length: 25 }, (_, at) => `<path d="M${176 + at * 12} 570v34" stroke="#d8d0bd" stroke-width="3"/>`).join('')}`);
  const cupPhoto = await drawn('<ellipse cx="310" cy="520" rx="170" ry="26" fill="#e3dccb"/><path d="M180 220h260c0 180-30 290-130 290s-130-110-130-290z" fill="#a4552f"/><ellipse cx="310" cy="220" rx="130" ry="28" fill="#6b341b"/><path d="M432 270c70-14 92 100-22 118" fill="none" stroke="#a4552f" stroke-width="26"/>');
  const lists = async (title_en, title_am, price_santim, picture) => {
    const form = { category_id: category, title_en, title_am, description_en: `${title_en}, made by hand.`, condition: 'new', handmade: true, price_santim, quantity: 6, delivers_by_seller_rider: true, offers_shop_collection: true, accepts_banned_list: true };
    return done(owner.evaluate(async ({ path, listing, photo }) => {
      const body = new FormData();
      body.append('listing', JSON.stringify(listing));
      body.append('photos', new Blob([new Uint8Array(photo)], { type: 'image/png' }), 'photo.png');
      const csrf = decodeURIComponent(document.cookie.match(/markx_csrf=([^;]+)/)[1]);
      const answer = await fetch(path, { method: 'POST', body, headers: { 'X-CSRF-Token': csrf, 'X-MarkX-Client': 'web' } });
      return { status: answer.status, body: await answer.json() };
    }, { path: `/api/v1/seller/${id}/listings`, listing: form, photo: [...picture] }), 'the listing');
  };
  const scarf = await lists(`Cotton scarf ${RUN} (DEMO)`, `የጥጥ ሻርፕ ${RUN} (ማሳያ)`, 145_000, scarfPhoto);
  const cup = await lists(`Clay cup ${RUN} (DEMO)`, `የሸክላ ኩባያ ${RUN} (ማሳያ)`, 9_000, cupPhoto);
  // The photos are made ready, and what has one is found.
  const worker = spawnSync('uv', ['run', 'python', '-m', 'markx.worker', '--once'], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(worker.status === 0, `the worker pass failed: ${worker.stderr.slice(-400)}`);
  expect((await done(caller(visitor)('GET', `/api/v1/search?q=${RUN}&lang=en`), 'the search')).total === 2, 'what the shop listed is not found');
  await inBoth(owner, `/seller/${id}/listings/new`, 'new-listing', (t) => [t.sending.goesAll]);
  await inBoth(visitor, `/s/${slug}`, 'shop-page', (t, lang) => [t.sends.title, lang === 'am' ? 'ባሕር ዳር' : 'Bahir Dar', t.sends.byTransport, lang === 'am' ? 'በቪዲዮ ጥሪ' : 'video call']);
  console.log('2 a shop in Bahir Dar applied, was seen in a video call and says where it sends; its page says both, and a price above the highest was refused in words');

  // 3. Somebody in Mekelle.
  const phone = `0914${RUN.slice(0, 6)}`;
  const buyer = await open('the buyer', phone);
  await line(buyer).getByRole('link').tap();
  await buyer.getByLabel(en.town.field).fill('mekelle');
  await main(buyer).locator('[data-place-finder] li button', { hasText: 'Mekelle' }).first().tap();
  await buyer.waitForURL(`${BASE}/en`);
  const read = { fee: 32_050, more: 34_000 };
  await inBoth(buyer, `/search?q=${RUN}`, 'results', (t, lang) => [`${t.town.deliverTo} ${lang === 'am' ? 'መቀሌ' : 'Mekelle'}`, lang === 'am' ? '5 ቀን' : '5 days']);
  await inBoth(buyer, `/p/${scarf.slug}`, 'product', (t, lang) => lang === 'am' ? ['መቀሌ', '5 ቀን', t.product.byTransport] : [`Delivered to Mekelle for ${birr(read.fee)}, within 5 days`, `Total with delivery: ${birr(145_000 + read.fee)}`, t.product.byTransport]);
  const asks = async (fee_santim, days) => done(asShop('PUT', `/api/v1/seller/${id}/delivery`, { own_town: 'shop', own: { carrier: 'seller_rider', fee_santim: 6_000, days: 1 }, other_towns: 'all', carrier: 'transport', others: { carrier: 'transport', fee_santim: 25_000, days: 4 }, prices: [{ town: 'mekelle', fee_santim, days }] }), 'the price');
  await done(caller(buyer)('PUT', `/api/v1/cart/items/${scarf.offer_id}`, { quantity: 1 }), 'the cart');
  await inBoth(buyer, '/cart', 'cart', (t, lang) => [lang === 'am' ? 'መቀሌ' : 'Mekelle', lang === 'am' ? '5 ቀን' : '5 days']);
  await at(buyer, 'en', '/checkout');
  const c = en.checkout;
  const form = main(buyer).locator('form').first();
  await form.locator('input[name=recipient]').fill('Selam Hagos (DEMO)');
  await form.locator('input[name=phone]').fill(phone);
  await form.locator('input[name=phone2]').fill(`0924${RUN.slice(0, 6)}`);
  expect(await form.locator('[data-place-chosen=mekelle]').count() === 1, 'the place that was said once is asked for again');
  await form.locator('input[name=landmark]').fill('Behind the demo stadium');
  await button(form, c.saveAddress).tap();
  await main(buyer).getByText(c.transportPay).first().waitFor();
  expect(await main(buyer).locator('input[name=payment][value=cash]').count() === 0, 'cash is offered for what a bus brings');
  await accessible(buyer, 'the checkout, for goods that come by bus (en)');
  await shot(buyer, 'checkout', 'en');
  await alsoAmharic(async (t) => {
    await at(buyer, 'am', '/checkout');
    await main(buyer).getByText(t.checkout.transportPay).first().waitFor();
    await shot(buyer, 'checkout', 'am');
    await buyer.locator('[data-so-far]').getByRole('button', { name: t.checkout.review }).tap();
    await main(buyer).locator('section[aria-labelledby=step4]').waitFor();
    await shot(buyer, 'review', 'am');
    await asks(read.more, 6);
    await main(buyer).locator('section[aria-labelledby=step4] button').last().tap();
    await main(buyer).getByRole('alert').filter({ hasText: t.apiErrors.delivery_changed }).waitFor();
    await shot(buyer, 'price-changed', 'am');
    await asks(read.fee, 5);
    await at(buyer, 'en', '/checkout');
    await main(buyer).getByText(c.transportPay).first().waitFor();
  });
  await buyer.locator('[data-so-far]').getByRole('button', { name: 'Review' }).tap();
  const review = main(buyer).locator('section[aria-labelledby=step4]');
  await review.waitFor();
  const reviewed = (await review.innerText()).replace(/\s+/g, ' ');
  for (const words of ['Mekelle', '5 days', birr(145_000 + read.fee)]) expect(reviewed.includes(words), `the review does not say "${words}": ${reviewed}`);
  await shot(buyer, 'review', 'en');
  // In this minute the shop asks more and needs longer.
  await asks(read.more, 6);
  await button(main(buyer), new RegExp('^Place order')).tap().catch(() => main(buyer).getByRole('button', { name: /^Place order/ }).tap());
  await main(buyer).getByRole('alert').filter({ hasText: en.apiErrors.delivery_changed }).waitFor();
  expect((await done(caller(buyer)('GET', '/api/v1/me/orders'), 'the orders')).length === 0, 'an order was placed at a price that nobody read');
  await accessible(buyer, 'the price of the delivery changed at the last moment (en)');
  await shot(buyer, 'price-changed', 'en');
  await buyer.locator('[data-so-far]').getByRole('button', { name: 'Review' }).tap();
  await review.getByText(birr(145_000 + read.more)).first().waitFor();
  await main(buyer).getByRole('button', { name: /^Place order/ }).tap();
  await buyer.waitForURL(/\/en\/orders\/[0-9a-f-]{36}/);
  const order = new URL(buyer.url()).pathname.split('/').at(-1);
  await asks(read.fee, 5);
  console.log('3 the same price and days on the card, on the product, in the cart and at the checkout; when the shop changed them in that minute nothing was ordered; no cash for a bus; a second number for when the first is off');

  // 4. By bus.
  const mine = async () => (await done(caller(buyer)('GET', `/api/v1/me/orders/${order}`), 'the order')).seller_orders[0];
  const part = (await mine()).id;
  expect((await mine()).delivery_fee_santim === read.more && (await mine()).promised_hours === 144, 'the order does not keep what was read');
  const page = `/seller/${id}/orders/${part}`;
  await at(owner, 'en', page);
  await button(main(owner), s.confirm).tap();
  await button(main(owner), s.markReady).waitFor();
  await main(owner).getByText(`0924${RUN.slice(0, 6)}`.replace(/^0/, '+251')).first().waitFor();
  await button(main(owner), s.markReady).tap();
  await button(main(owner), s.sendFar).waitFor();
  await inBoth(owner, page, 'shop-sends', (t, lang) => [put(t.seller.farLead, { town: lang === 'am' ? 'መቀሌ' : 'Mekelle' })], async (_, t) => button(main(owner), t.seller.sendFar).first().tap());
  const day = inDays(3);
  await main(owner).locator('input[name=name]').fill('Selam Bus (DEMO)');
  await main(owner).locator('input[name=phone]').fill('0115 54 88 00');
  await main(owner).locator('input[name=arrives_on]').fill(day);
  await main(owner).locator('form').getByRole('button', { name: s.sendFar, exact: true }).tap();
  await main(owner).getByText('With Selam Bus (DEMO), 0115 54 88 00.').first().waitFor();
  expect(await main(owner).getByText(en.riderLink.title).count() === 0, 'a link for a rider stands there although a bus brings it');
  await inBoth(buyer, `/orders/${order}`, 'order', (t) => [t.orders.farTitle, 'Selam Bus (DEMO)', '0115 54 88 00', t.orders.far2, digits.slice(-4)]);
  await at(buyer, 'en', '/notifications').catch(() => undefined);
  await at(buyer, 'en', '/account?show=messages');
  await main(buyer).getByText(/is on its way by bus or another transport\. It should arrive on/).first().waitFor();
  const code = (await mine()).handover_code;
  await at(owner, 'en', page);
  await button(main(owner), s.handover).first().tap();
  await main(owner).getByText(s.codeByPhone).waitFor();
  await main(owner).locator('input[name=code]').fill(code);
  await main(owner).locator('form').getByRole('button', { name: s.handover, exact: true }).tap();
  await button(main(owner), s.recordPayment).waitFor();
  // Nobody took cash where it arrived (D-187): the page offers none, and says why.
  await inBoth(owner, page, 'shop-is-paid', (t) => [t.seller.noCashByBus], async (_, t) => button(main(owner), t.seller.recordPayment).first().tap());
  const paidBy = main(owner).locator('select[name=method]');
  expect(JSON.stringify(await paidBy.locator('option').evaluateAll((all) => all.map((one) => one.value))) === JSON.stringify(['telebirr', 'bank_transfer', 'ethqr']), `the ways in which a bus's goods were paid: ${await paidBy.innerText()}`);
  await main(owner).locator('form').getByRole('button', { name: s.recordPayment, exact: true }).tap();
  await main(owner).getByText(put(s.paid, { method: en.checkout.pay_telebirr })).waitFor();
  const { code: orderCode } = await done(caller(buyer)('GET', `/api/v1/me/orders/${order}`), 'the order');
  await inBoth(staff, `/admin/orders?code=${orderCode}`, 'staff-how-it-went', (t, lang) => [put(t.admin.wentByBus, { from: lang === 'am' ? 'ባሕር ዳር' : 'Bahir Dar', to: lang === 'am' ? 'መቀሌ' : 'Mekelle' }), 'Selam Bus (DEMO)', '0115 54 88 00']);
  expect((await mine()).status === 'delivered' && (await mine()).pay_to === null, 'paid, and the page still says where to pay');
  console.log('4 by bus: with whom, a number and the day stand on the order and in a message; the buyer sees where to pay once it is on its way, and the code goes by phone');

  // One parcel goes one way (D-181): a product that stays in Bahir Dar keeps the other one there. It is named.
  await done(asShop('PATCH', `/api/v1/seller/${id}/offers/${cup.offer_id}`, { own_town_only: true }), 'the cup, only in the town');
  for (const one of [scarf, cup]) await done(caller(buyer)('PUT', `/api/v1/cart/items/${one.offer_id}`, { quantity: 1 }), 'both in the cart');
  const stopped = (t, lang) => [t.cart.stops.replace('{place}', lang === 'am' ? 'መቀሌ' : 'Mekelle').split('{goods}')[0].trim(), lang === 'am' ? 'የሸክላ ኩባያ' : 'Clay cup', t.cart.stops.split('{goods}')[1].replace('. ', '').trim()];
  await inBoth(buyer, '/cart', 'cart-stopped', stopped);
  await inBoth(buyer, '/checkout', 'checkout-stopped', stopped, async (page) => main(page).locator('[data-stops-delivery]').waitFor());
  await done(caller(buyer)('DELETE', `/api/v1/cart/items/${cup.offer_id}`), 'the cup taken out');
  await at(buyer, 'en', '/cart');
  await main(buyer).getByText(`Delivery to Mekelle: ${birr(read.fee)}, within 5 days`).waitFor();
  await done(caller(buyer)('DELETE', `/api/v1/cart/items/${scarf.offer_id}`), 'the scarf taken out');
  await done(asShop('PATCH', `/api/v1/seller/${id}/offers/${cup.offer_id}`, { own_town_only: false }), 'the cup goes everywhere again');
  console.log('  a product that stays in the shop\'s town is named in the cart and at the checkout, and without it the rest is sent');

  // 5. A guest in a town that is not on the list.
  await done(caller(visitor)('PUT', `/api/v1/cart/items/${cup.offer_id}`, { quantity: 1 }), 'the guest\'s cart');
  await inBoth(visitor, '/checkout/guest', 'guest', () => [TOWN]);
  await visitor.fill('input[name=recipient]', 'Demo Guest');
  await visitor.fill('input[name=phone]', `0915${RUN.slice(0, 6)}`);
  await visitor.fill('input[name=landmark]', 'Beside the demo mill');
  await visitor.locator('main input[type=radio][name^=delivery]').first().waitFor();
  await visitor.locator('[data-so-far]').getByRole('button', { name: 'Review' }).tap();
  await main(visitor).getByRole('button', { name: /^Place order/ }).tap();
  await main(visitor).getByRole('heading', { name: new RegExp(String.raw`Your order ${SHORT}-[A-Z0-9]{6} is placed\.`) }).waitFor();
  const placed = (await main(visitor).innerText()).match(new RegExp(String.raw`${SHORT}-[A-Z0-9]{6}`))[0];
  await inBoth(staff, '/admin/orders?show=dear_delivery', 'dear-delivery', () => [placed]);
  await inBoth(staff, '/admin/places', 'places', (t) => [t.places.title, TOWN]);
  await done(asStaff('POST', '/api/v1/admin/delivery/towns', { region: 'oromia', name_en: TOWN, name_am: `መልካ ማሳያ ${RUN.slice(0, 4)}` }), 'the new town');
  // A browser keeps the list for five minutes: somebody else finds the town at once.
  const next = await open('somebody else');
  await at(next, 'am', '/deliver-to');
  await next.getByLabel(WORDS.am.town.field).fill('መልካ ማሳያ');
  await main(next).locator('[data-place-finder] li button', { hasText: RUN.slice(0, 4) }).waitFor();
  console.log('5 a guest in a town that is on no list ordered; staff saw its name and put it on the list; an order whose delivery costs more than the goods stands in a list of its own');

  // Staff set the highest price lower: the shop reads that nothing goes there now, and where to change it.
  const most = (value) => done(asStaff('PUT', '/api/v1/admin/settings/delivery.max_fee_santim', { value }), 'the highest price');
  await proveStaff(asStaff);
  await most(20_000);
  await inBoth(owner, `/seller/${id}`, 'shop-too-dear', (t) => [t.sending.tooDearTitle, t.sending.changePrice]);
  await inBoth(owner, `/seller/${id}/delivery`, 'shop-delivery-too-dear', (t, lang) => [t.sending.tooDear, put(t.sending.overNow, { price: lang === 'am' ? '200 ብር' : 'ETB 200' }), put(t.sends.notElsewhere, { town: lang === 'am' ? 'ባሕር ዳር' : 'Bahir Dar' })]);
  await most(300_000);
  console.log('  a highest price that is set lower stands on the shop\'s first page and beside each price that is above it');

  // 6. The shops of Addis Ababa.
  await at(buyer, 'en', '/p/tecno-spark-20');
  await main(buyer).getByText('This product is not delivered to Mekelle.').first().waitFor();
  await shot(buyer, 'not-sent-there', 'en');
  await alsoAmharic(async () => {
    await at(buyer, 'am', '/p/tecno-spark-20');
    await shot(buyer, 'not-sent-there', 'am');
  });
  await inBoth(buyer, '/account?show=addresses', 'addresses', (t) => [t.checkout.phone2, t.checkout.phone2Hint], async (page, t) => {
    // The form comes when it is opened.
    await main(page).locator('summary').filter({ hasText: t.account.addressAdd }).tap();
    await main(page).locator('input[name=phone2]').waitFor();
  });
  // One takes the place of the other, and the keyboard goes with it.
  await button(main(buyer).locator('[data-place-chosen]'), en.town.change).tap();
  await keyboardAt(buyer, 'search', 'after "Change"');
  await buyer.keyboard.type('awasa');
  await main(buyer).locator('[data-place-finder] li button', { hasText: 'Hawassa' }).waitFor();
  await buyer.keyboard.press('Enter');
  await main(buyer).locator('[data-place-chosen=hawassa]').waitFor();
  await keyboardAt(buyer, en.town.change, 'after a place was chosen');
  await inBoth(buyer, '', 'home', (t, lang) => [`${t.town.deliverTo} ${lang === 'am' ? 'መቀሌ' : 'Mekelle'}`]);
  const { offers } = await done(caller(visitor)('GET', '/api/v1/catalog/products/tecno-spark-20/offers?zone=bole'), 'the offers in Addis Ababa');
  const brought = offers.find((one) => one.delivery_method === 'seller_rider');
  expect(brought?.delivery_fee_santim === 15_000 && brought.delivery_promised_hours === 24, `in Addis Ababa ${BRAND}'s price no longer holds: ${JSON.stringify(brought)}`);
  for (const [who, path, name, says] of [[visitor, '/help', 'help', (t) => [t.help.deliveryText]], [visitor, '/selling', 'guide', (t) => [t.guide.sendTitle]], [staff, '/admin/delivery', 'staff-prices', (t) => [t.admin.deliveryTitle]]]) await inBoth(who, path, name, says);
  console.log(`6 the shops of Addis Ababa sell at ${BRAND}'s prices as before; elsewhere their products say that they are not sent there`);

  nothingElseWentWrong([['the shop', 422], ['the buyer', 409], ...(shots ? [['the buyer', 409]] : [])]);
  console.log('ALL OF ETHIOPIA: ALL PASSED');
} finally {
  await browser.close();
}
