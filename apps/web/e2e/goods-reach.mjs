// Goods really reach the buyer (D-182), on a 360-pixel phone with a touch screen, in a real browser
// against a running API (8000) and web app (3000) filled by scripts/seed_demo.py (DEMO data):
//
//   MARKX_DEMO_TOTP_SECRET=... node e2e/goods-reach.mjs [screenshot-folder]
//
// Staff have set no price for any area of Addis Ababa here, as on a site that begins; the prices of the
// demo data are put back at the end.
//
// 1. A new shop in Addis Ababa puts up its products before it says where it sends. Its Seller centre
//    says that nothing of it is brought to anybody yet, with the way there; no page of a buyer, no
//    help and no guide promises MarkX's price: the goods are for pick-up.
// 2. Somebody without an account picks one up: the cart, the checkout and their own page say so, and
//    once the shop has accepted, where it is, when it is open, and the code.
// 3. The shop says where it sends. It is asked once whether its three products for pick-up only go
//    too; until it answers nothing changes, and with one press all of them go.
//
// Everything in English and in Amharic, with the accessibility check.
import { spawnSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

import { accessible, BASE, caller, expect, fits, main, nothingElseWentWrong, PHONE, signIn, signInStaff, watch } from './phone.mjs';
import { choosePlace } from './place.mjs';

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
const TOWN = { en: 'Addis Ababa', am: 'አዲስ አበባ' };
const PROMISE = /MarkX.s (own )?price|price of its own|የማርክኤክስ ዋጋ|በማርክኤክስ ዋጋ/;

const shot = async (page, name, lang) => {
  if (!shots) return;
  await page.addStyleTag({ content: '.bottom-bar, .buy-bar { position: static !important; }' });
  for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
    await page.setViewportSize(size);
    await page.waitForTimeout(200);
    await page.screenshot({ path: `${shots}/goods-reach-${name}-${device}-${lang}.png`, fullPage: true });
  }
};
const at = (page, lang, path) => page.goto(`${BASE}/${lang}${path}`, { waitUntil: 'networkidle' });
/** The page in both languages: what it says, and what it must not say. */
const inBoth = async (page, path, name, says, never = () => []) => {
  for (const lang of LANGS) {
    await at(page, lang, path);
    const words = (await main(page).innerText()).replace(/\s+/g, ' ');
    for (const part of says(WORDS[lang], lang)) expect(words.includes(part), `${name} (${lang}) does not say "${part}": ${words.slice(0, 2500)}`);
    for (const part of never(WORDS[lang], lang)) expect(!words.includes(part), `${name} (${lang}) says "${part}"`);
    expect(!PROMISE.test(words), `${name} (${lang}) promises MarkX's price: ${words.match(PROMISE)?.[0]}`);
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
const staff = await (await browser.newContext(PHONE)).newPage();
let prices = [];
const setPrices = async (is_active) => {
  for (const { zone, ...rate } of prices) await done(caller(staff)('PUT', `/api/v1/admin/delivery/zones/${zone}/rates`, { ...rate, is_active }), "MarkX's price");
};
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
  watch(staff, 'staff');
  await signInStaff(staff, TOTP);
  const asStaff = caller(staff);
  const zones = await done(asStaff('GET', '/api/v1/admin/delivery/zones'), 'the zones');
  prices = zones.flatMap((zone) => zone.rates.filter((rate) => rate.is_active).map(({ method, fee_santim, promised_hours }) => ({ zone: zone.id, method, fee_santim, promised_hours })));
  expect(prices.length > 0, "the demo data has no price of MarkX's");
  await setPrices(false);
  await inBoth(staff, '/admin/delivery', 'staff-prices', (t) => [t.admin.deliveryLead]);

  // 1. A new shop in Addis Ababa.
  const digits = `09${RUN}`;
  const owner = await open('the shop', digits, '/en/seller');
  const s = en.seller;
  const address = 'Merkato, Demo Street, shop 12 (demo)';
  for (const [field, value] of Object.entries({ legal_name: 'Merkato Pots PLC (DEMO)', trade_name: `Merkato Pots ${RUN}`, tin: `00${RUN}`, licence_number: `AA/14/${RUN}`, contact_phone: digits, shop_address: address })) await main(owner).locator(`[name=${field}]`).fill(value);
  await choosePlace(main(owner), 'Addis Ababa');
  await button(main(owner), s.applySend).tap();
  await owner.waitForURL(/\/en\/seller\/[0-9a-f-]{36}$/);
  const id = new URL(owner.url()).pathname.split('/').at(-1);
  const asShop = caller(owner);
  const paper = { name: 'paper.png', mimeType: 'image/png', buffer: await owner.screenshot() };
  for (const type of ['owner_id', 'business_licence', 'tin_certificate', 'shop_photo']) {
    await main(owner).locator(`input[type=file][name=${type}]`).setInputFiles(paper);
    await main(owner).locator('[data-box=sent]', { has: owner.locator(`input[name=${type}]`) }).waitFor();
  }
  await done(asShop('PUT', `/api/v1/seller/${id}/payout-account`, { kind: 'bank', provider_name: 'Demo Bank', account_name: 'Merkato Pots PLC (DEMO)', account_number: `1000${RUN}` }), 'the account');
  await done(asShop('POST', `/api/v1/seller/${id}/submit`), 'the application');
  for (const one of (await done(asStaff('GET', `/api/v1/admin/sellers/${id}`), 'the application')).documents) await done(asStaff('POST', `/api/v1/admin/sellers/${id}/documents/${one.id}/review`, { decision: 'accepted' }), 'a paper');
  await done(asStaff('POST', `/api/v1/admin/sellers/${id}/approve`, { verification_level: 2, seen: 'visit', payout_account_name_matches: true }), 'the approval');
  const slug = (await done(asShop('GET', '/api/v1/me'), 'the shop')).sellers.find((one) => one.seller_id === id).store_slug;
  // Open the whole day, so that the journey may run at any hour.
  await done(asShop('PUT', `/api/v1/seller/${id}/hours`, { week: Array(7).fill({ open: '00:00', close: '24:00' }) }), 'the hours');

  const all = (nodes) => nodes.flatMap((node) => [node, ...all(node.children ?? [])]);
  const category = all(await done(asShop('GET', '/api/v1/catalog/categories'), 'the categories')).find((one) => one.slug === 'handmade-and-crafts').id;
  const drawn = async (colour) => {
    const board = await browser.newPage({ viewport: { width: 640, height: 640 } });
    await board.setContent(`<body style="margin:0;background:#f4f1ea"><svg viewBox="0 0 640 640" width="640" height="640"><ellipse cx="320" cy="540" rx="190" ry="26" fill="#e3dccb"/><path d="M230 150h180l20 60c60 50 90 120 90 180 0 90-80 150-200 150s-200-60-200-150c0-60 30-130 90-180z" fill="${colour}"/><ellipse cx="320" cy="150" rx="90" ry="18" fill="#3c1d10"/></svg></body>`);
    const picture = await board.screenshot();
    await board.close();
    return picture;
  };
  const lists = async (title_en, title_am, price_santim, colour) => {
    const form = { category_id: category, title_en, title_am, description_en: `${title_en}, made by hand.`, condition: 'new', handmade: true, price_santim, quantity: 6, delivers_by_seller_rider: false, delivers_by_partner_courier: false, offers_shop_collection: true, accepts_banned_list: true };
    return done(owner.evaluate(async ({ path, listing, photo }) => {
      const body = new FormData();
      body.append('listing', JSON.stringify(listing));
      body.append('photos', new Blob([new Uint8Array(photo)], { type: 'image/png' }), 'photo.png');
      const csrf = decodeURIComponent(document.cookie.match(/markx_csrf=([^;]+)/)[1]);
      const answer = await fetch(path, { method: 'POST', body, headers: { 'X-CSRF-Token': csrf, 'X-MarkX-Client': 'web' } });
      return { status: answer.status, body: await answer.json() };
    }, { path: `/api/v1/seller/${id}/listings`, listing: form, photo: [...await drawn(colour)] }), 'the listing');
  };
  const pots = [];
  for (const [name, amharic, price, colour] of [['Coffee pot', 'ጀበና', 65_000, '#5a2c18'], ['Water jar', 'እንስራ', 120_000, '#a4552f'], ['Clay stove', 'የሸክላ ምድጃ', 89_000, '#7b3b22']]) pots.push(await lists(`${name} ${RUN} (DEMO)`, `${amharic} ${RUN} (ማሳያ)`, price, colour));
  const worker = spawnSync('uv', ['run', 'python', '-m', 'markx.worker', '--once'], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(worker.status === 0, `the worker pass failed: ${worker.stderr.slice(-400)}`);

  await inBoth(owner, `/seller/${id}`, 'seller-centre', (t, lang) => [t.sending.nothingTitle, put(t.sending.nothing, { town: TOWN[lang] }), t.firstSteps.delivery]);
  await inBoth(owner, `/seller/${id}/listings/new`, 'new-listing', (t, lang) => [put(t.sending.pickUpOnly, { town: TOWN[lang] })]);
  const visitor = await open('a visitor');
  await inBoth(visitor, `/p/${pots[0].slug}`, 'product', (t, lang) => [put(t.product.pickUpOnly, { town: TOWN[lang] })], (t) => [t.product.deliveryAsk]);
  await inBoth(visitor, `/s/${slug}`, 'shop-page', (t, lang) => [put(t.sends.nowhere, { town: TOWN[lang] })]);
  await inBoth(visitor, '/help', 'help', (t) => [t.help.deliveryGuest, t.help.guestCollect]);
  await inBoth(visitor, '/selling', 'guide', (t) => [t.guide.send3]);
  console.log("1 a new shop in Addis Ababa reads that nothing of it is brought to anybody yet; no page promises MarkX's price where there is none");

  // 2. Somebody without an account picks it up.
  await at(visitor, 'en', `/p/${pots[0].slug}`);
  await main(visitor).getByRole('button', { name: en.product.addToCart }).first().tap();
  await visitor.waitForResponse((answer) => answer.url().includes('/cart/items/') && answer.ok());
  for (const lang of LANGS) {
    const c = WORDS[lang].checkout;
    await at(visitor, lang, '/checkout/guest');
    await visitor.fill('input[name=recipient]', 'Guest Tigist (DEMO)');
    await visitor.fill('input[name=phone]', `0915${RUN.slice(0, 6)}`);
    await choosePlace(visitor, 'Bole Medhanialem');
    await visitor.fill('input[name=landmark]', 'Behind the demo church');
    const collect = main(visitor).locator('label', { hasText: c.method_shop_collection }).getByRole('radio');
    await collect.waitFor();
    expect(await collect.isChecked(), 'the only way is not the chosen one');
    await main(visitor).getByText(c.pay_cash_shop).first().waitFor();
    await accessible(visitor, `a guest who picks it up, at the checkout (${lang})`);
    await shot(visitor, 'guest-checkout', lang);
  }
  await button(main(visitor), en.checkout.review).tap();
  await main(visitor).getByText(en.checkout.grandTotal).waitFor();
  await main(visitor).getByRole('button', { name: en.checkout.place }).tap();
  const link = new URL(await main(visitor).locator('[data-guest-link]').innerText());
  expect(link.pathname.startsWith('/en/track/'), `the link: ${link}`);
  const page = `${link.pathname.slice(3)}${link.search}`;
  await inBoth(visitor, page, 'guest-order-waits', (t) => [t.status.placed], (t) => [t.orders.pickUpTitle, address]);
  const [order] = await done(asShop('GET', `/api/v1/seller/${id}/orders`), 'the orders');
  await done(asShop('POST', `/api/v1/seller/${id}/orders/${order.id}/confirm`), 'the acceptance');
  await inBoth(visitor, page, 'guest-order-accepted', (t) => [t.orders.pickUpTitle, address, t.orders.pickUpWait, t.opening.open]);
  await done(asShop('POST', `/api/v1/seller/${id}/orders/${order.id}/ready`), 'it is packed');
  await inBoth(visitor, page, 'guest-order-ready', (t) => [t.orders.pickUpTitle, address, t.orders.handoverTitle], (t) => [t.orders.pickUpWait]);
  const code = (await main(visitor).locator('[data-handover-code] p[aria-label]').getAttribute('aria-label')).replaceAll(' ', '');
  await done(asShop('POST', `/api/v1/seller/${id}/orders/${order.id}/handover`, { code }), 'the code');
  await inBoth(visitor, page, 'guest-order-done', (t) => [t.steps.collected], (t) => [t.orders.pickUpTitle]);
  console.log('2 somebody without an account picked it up: once the shop had accepted, their page said where it is, when it is open, and the code');

  // 3. The shop says where it sends, and is asked once.
  await at(owner, 'en', `/seller/${id}`);
  await main(owner).locator('section[aria-labelledby=nothing-sent]').getByRole('link', { name: en.sending.sayWhere }).tap();
  await owner.waitForURL(`${BASE}/en/seller/${id}/delivery`);
  const w = en.sending;
  expect(await main(owner).getByText(w.ownMarkx).count() === 0, "MarkX's price can be chosen although there is none");
  await main(owner).getByLabel(w.ownShop).check();
  const near = main(owner).locator('fieldset').first();
  await near.getByLabel(w.price).fill('130');
  await near.getByLabel(w.days).fill('1');
  await button(main(owner), w.save).tap();
  await main(owner).getByText(w.saved).waitFor();
  const asked = main(owner).locator('#send-too');
  await asked.getByRole('heading', { name: put(w.askTitle, { count: 3 }) }).waitFor();
  const goes = async () => (await done(asShop('GET', `/api/v1/seller/${id}/offers?lang=en`), 'the offers')).filter((one) => one.delivers_by_seller_rider).length;
  expect(await goes() === 0, 'a product goes before the shop has said so');
  await inBoth(owner, `/seller/${id}`, 'seller-centre-asked', (t) => [put(t.sending.askTitle, { count: 3 }), t.sending.askGo], (t) => [t.sending.nothingTitle]);
  await inBoth(owner, `/seller/${id}/delivery`, 'delivery-asked', (t) => [put(t.sending.askTitle, { count: 3 }), t.sending.askAll, t.sending.askChoose, t.sending.askNone]);
  for (const lang of LANGS) {
    await at(owner, lang, `/seller/${id}/delivery`);
    await button(asked, WORDS[lang].sending.askChoose).tap();
    await asked.locator('input[name=offer]').nth(2).waitFor();
    await accessible(owner, `choosing which products go (${lang})`);
    await fits(owner, `choosing which products go (${lang})`);
    await shot(owner, 'choose', lang);
  }
  await at(owner, 'en', `/seller/${id}/delivery`);
  await button(asked, w.askAll).tap();
  await main(owner).getByText(put(w.askedSent, { count: 3 })).waitFor();
  expect(await goes() === 3, 'not all of them go');
  await inBoth(owner, `/seller/${id}/delivery`, 'delivery-answered', (t) => [t.sending.title], (t) => [put(t.sending.askTitle, { count: 3 })]);
  await at(visitor, 'en', `/p/${pots[1].slug}`);
  await main(visitor).getByText('for ETB 130, within').first().waitFor();
  console.log('3 the shop said where it sends, was asked once about its three products for pick-up only, and with one press all of them go');
  nothingElseWentWrong([]);
  console.log('all steps passed');
} finally {
  await setPrices(true).catch((error) => console.error(`the demo prices were not put back: ${error.message}`));
  await browser.close();
}
