// Saying no to somebody (D-216), on a 360-pixel phone in a real browser against a running API (8000) and web app
// (3000) filled by scripts/seed_demo.py (DEMO data). The API needs the test-only values of `telegram-connection`,
// and so does this one: it plays Telegram. Nothing leaves this machine:
//
//   MARKX_TELEGRAM_WEBHOOK_SECRET=… MARKX_DEMO_TOTP_SECRET=… node e2e/saying-no.mjs [screenshot-folder]
//
// 1. Somebody without an account hides a shop: its goods, offers and page are gone for this browser alone, and
//    a list brings it back.
// 2. Somebody reads a question and its answer, and wants to see nothing more from whoever asked: the words go at
//    once, and nobody learns who it was. It comes back from the list.
// 3. A shop takes no more orders from a buyer: what is open goes on, the buyer reads it on the product's page and
//    in the cart, and somebody else beside them nothing. The shop takes orders again. It reports the buyer too.
// 4. A shop takes orders only with a confirmed phone number, from a sum on: the product says so, and one press in
//    Telegram is enough.
// 5. Staff see the report with the order, and the page "Shut out by shops".
import { randomInt, randomUUID } from 'node:crypto';
import { createRequire } from 'node:module';

import { messages } from './name.mjs';
import { accessible, BASE, caller, expect, fits, letters, main, nothingElseWentWrong, PHONE, same, SHOPS, signIn, signInStaff, watch, weigh, weightOf } from './phone.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const API = process.env.MARKX_API_ORIGIN || 'http://127.0.0.1:8000';
const SECRET = process.env.MARKX_TELEGRAM_WEBHOOK_SECRET;
expect(SECRET, 'set MARKX_TELEGRAM_WEBHOOK_SECRET to the test-only value the API was started with');
const shots = process.argv[2];
const WORDS = { en: messages('en'), am: messages('am') };
const LANGS = ['am', 'en'];
const fill = (text, values) => text.replace(/\{(\w+)\}/g, (_, key) => values[key]);
const RUN = `${randomInt(1e5, 1e6)}`;
const STORE = 'merkato-mobile';
let updateId = randomInt(1_000_000_000);
async function bot(telegram, message) {
  const from = { id: telegram, is_bot: false, first_name: 'Journey', language_code: 'en' };
  const answer = await fetch(`${API}/api/v1/telegram/webhook`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Telegram-Bot-Api-Secret-Token': SECRET }, body: JSON.stringify({ update_id: ++updateId, message: { message_id: 1, date: Math.floor(Date.now() / 1000), chat: { id: telegram, type: 'private' }, from, ...message } }) });
  expect(answer.status === 200, `the webhook answered ${answer.status}`);
}

const browser = await chromium.launch();
const open = async (who) => {
  const page = await (await browser.newContext({ ...PHONE, ...(shots ? { deviceScaleFactor: 2 } : {}) })).newPage();
  page.setDefaultTimeout(15_000);
  watch(page, who);
  return page;
};
const done = async (answer, what) => {
  const { status, body } = await answer;
  expect(status >= 200 && status < 300, `${what}: ${status} ${JSON.stringify(body)}`);
  return body;
};
const look = async (page, name, lang, part) => {
  await accessible(page, `${name} (${lang})`);
  await fits(page, `${name} (${lang})`);
  await letters(page, 2);
  await fits(page, `${name} (${lang}), letters twice as large`);
  await letters(page, 1);
  if (!shots) return;
  for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
    await page.setViewportSize(size);
    if (part) await part.evaluate((element) => element.scrollIntoView({ block: 'center' }));
    await page.waitForTimeout(300);
    await page.screenshot({ path: `${shots}/saying-no-${name}-${device}-${lang}.png` });
  }
};
const says = async (page, words) => main(page).getByText(words).first().waitFor();

// What this shop sells, one other shop beside it.
const shop = await open('shop');
await shop.goto(`${BASE}/en/sign-in`);
await signIn(shop, SHOPS[STORE]);
await shop.waitForURL((url) => !url.pathname.includes('sign-in'));
const asShop = caller(shop);
const mine = (await asShop('GET', '/api/v1/me')).body.sellers.find((one) => one.store_slug === STORE);
const seller = `/seller/${mine.seller_id}`;
const offers = await done(asShop('GET', `/api/v1/catalog/stores/${STORE}/offers?lang=en&limit=200`), 'what it sells');
const sold = offers.filter((one) => one.in_stock && !one.comes_in && !one.digital_delivery && one.made_to_order_days === null && one.price_santim < 2_000_000);
const listed = sold[0];
expect(listed, 'the shop sells nothing that somebody new may order');

// 1. A shop is hidden.
const visitor = await open('visitor');
const beside = await open('beside');
const asVisitor = caller(visitor);
for (const lang of LANGS) {
  const t = WORDS[lang].hidden;
  await visitor.goto(`${BASE}/${lang}/s/${STORE}`, { waitUntil: 'networkidle' });
  const hide = main(visitor).locator('[data-hide-shop]').last();
  await hide.locator('summary').tap();
  await look(visitor, 'shop-page', lang, hide);
  await hide.getByRole('button', { name: t.shopYes }).tap();
  await visitor.waitForURL(`${BASE}/${lang}/hidden`);
  await says(visitor, fill(t.shopDone, { shop: mine.trade_name ?? '' }));
  await visitor.waitForFunction(() => document.activeElement?.getAttribute('role') === 'status');
  await says(visitor, t.inThisBrowser);
  await look(visitor, 'list', lang);
  await visitor.goto(`${BASE}/${lang}/s/${STORE}`, { waitUntil: 'networkidle' });
  await main(visitor).locator('[data-shop-hidden]').waitFor();
  await look(visitor, 'shop-hidden', lang);
  await visitor.goto(`${BASE}/${lang}`, { waitUntil: 'networkidle' });
  expect(!(await main(visitor).innerText()).includes(mine.trade_name), 'the home page still has goods of the hidden shop');
  await visitor.goto(`${BASE}/${lang}/search?q=${encodeURIComponent(listed.product_name)}`, { waitUntil: 'networkidle' });
  expect(!(await main(visitor).innerText()).includes(mine.trade_name), 'the search still has goods of the hidden shop');
  await beside.goto(`${BASE}/${lang}`, { waitUntil: 'networkidle' });
  expect((await main(beside).innerText()).includes(mine.trade_name), 'somebody else does not see the shop any more');
  // And back: in Amharic on its own page, in English from the list.
  await visitor.goto(`${BASE}/${lang}/${lang === 'am' ? `s/${STORE}` : 'hidden'}`, { waitUntil: 'networkidle' });
  await main(visitor).getByRole('button', { name: t.back }).first().tap();
  if (lang === 'am') await main(visitor).getByRole('heading', { level: 1, name: mine.trade_name }).waitFor();
  else {
    await says(visitor, t.isBack);
    await says(visitor, t.none);
    await look(visitor, 'list-empty', lang);
  }
}
console.log('1 a shop is hidden in this browser alone, and comes back from its page and from the list');

// 2. Nothing more from whoever asked.
const register = async (page, name) => done(caller(page)('POST', '/api/v1/auth/email/register', { name, email: `${name.split(' ')[0].toLowerCase()}.${RUN}@example.com`, password: 'seven green umbrellas', language: 'en', bot_token: 'person' }), 'the account');
const rude = await open('whoever asks');
await rude.goto(`${BASE}/en`);
await register(rude, 'Rude Demo');
for (const lang of LANGS) {
  const words = `${lang === 'am' ? 'ይህ ሌብነት ነው?' : 'Is this a fraud?'} ${RUN}`;
  const asked = await done(caller(rude)('POST', `/api/v1/catalog/products/${listed.product_slug}/questions`, { store_slug: STORE, question: words, idempotency_key: randomUUID().replaceAll('-', '') }), 'the question');
  await done(asShop('POST', `/api/v1${seller}/questions/${asked[0].id}/answer`, { answer: lang === 'am' ? 'አይደለም። ይምጡና ይመልከቱ።' : 'No. Come and see.' }), 'the answer');
  const t = WORDS[lang].hidden;
  await visitor.goto(`${BASE}/${lang}/p/${listed.product_slug}#questions`, { waitUntil: 'networkidle' });
  const one = main(visitor).locator('[data-question]', { hasText: words });
  await one.waitFor();
  await one.getByText(WORDS[lang].report.question).tap();
  await one.getByLabel(WORDS[lang].report.whatPerson).waitFor();
  await look(visitor, 'question', lang, one);
  await one.getByRole('button', { name: t.person }).tap();
  const gone = main(visitor).locator('[data-hide-person]', { hasText: t.personDone });
  await gone.waitFor();
  expect(!(await main(visitor).locator('[data-gone]').innerText()).includes(words), 'the words still stand there');
  await look(visitor, 'person-gone', lang, gone);
  await visitor.reload({ waitUntil: 'networkidle' });
  expect(!(await main(visitor).innerText()).includes(words), 'the words are there again');
  await visitor.goto(`${BASE}/${lang}/hidden`, { waitUntil: 'networkidle' });
  const text = await main(visitor).innerText();
  expect(!text.includes('Rude'), 'the list says who it is');
  if (lang === 'en') await look(visitor, 'list-person', lang);
  await main(visitor).getByRole('button', { name: t.back }).first().tap();
  await says(visitor, t.isBack);
  expect((await done(asVisitor('GET', '/api/v1/hidden'), 'the list')).people.length === 0, 'the person is still on the list');
}
console.log('2 nothing more from whoever asked, and nobody learns who it was');

// 3. A shop takes no more orders from a buyer.
const phone = `0955${RUN}`;
const guest = await open('guest');
await guest.goto(`${BASE}/en`);
const asGuest = caller(guest);
const area = (await done(asGuest('GET', '/api/v1/delivery/zones'), 'the areas')).find((zone) => zone.code === 'bole').areas[0];
const telegram = 860_000_000 + randomInt(1e7);
async function confirms(page) {
  const { link } = await done(caller(page)('POST', '/api/v1/checkout/number', {}), 'the link to the bot');
  await bot(telegram, { text: `/start ${new URL(link).searchParams.get('start')}` });
  await bot(telegram, { contact: { phone_number: `+251${phone.slice(1)}`, first_name: 'Journey', user_id: telegram } });
}
await confirms(guest);
const who = { recipient_name: `Demo Guest ${RUN}`, phone, delivery_area_id: area.id, landmark: 'The demo gate' };
const deliveries = [{ store_slug: STORE, method: 'seller_rider' }];
await done(asGuest('PUT', `/api/v1/cart/items/${listed.id}`, { quantity: 1 }), 'the cart');
const quote = await done(asGuest('POST', '/api/v1/checkout/guest/quote', { guest: who, deliveries }), 'the quote');
const placed = await done(asGuest('POST', '/api/v1/checkout/guest', { guest: who, deliveries, payment_method: 'cash', expected_total_santim: quote.grand_total_santim, idempotency_key: `saying-no-${RUN}`, bot_token: 'person' }), 'the order');
const part = (await done(asShop('GET', `/api/v1${seller}/orders?limit=50`), 'the orders of the shop')).find((one) => one.order_code === placed.order_code);
await done(asShop('POST', `/api/v1${seller}/orders/${part.id}/confirm`, {}), 'confirm');
const r = (lang) => WORDS[lang].refusing;
for (const lang of LANGS) {
  await shop.goto(`${BASE}/${lang}${seller}/orders/${part.id}`, { waitUntil: 'networkidle' });
  await main(shop).getByRole('link', { name: r(lang).toThisOrder }).tap();
  await shop.waitForURL(new RegExp(`${seller}/refused\\?order=`));
  const whom = main(shop).locator('[data-whom]');
  await whom.getByText(who.recipient_name).waitFor();
  await look(shop, 'shop-refuses', lang, whom);
  await whom.getByRole('button', { name: r(lang).press }).tap();
  await whom.getByText(r(lang).done).first().waitFor();
  await shop.waitForLoadState('networkidle');
  await look(shop, 'shop-list', lang, main(shop).locator('[aria-labelledby=refused]'));
  // The buyer, on the product's page and in the cart: said of the number that was confirmed here, and the way goes
  // on, for somebody else of the family may type their own.
  const no = fill(lang === 'am' ? '{shop} በዚህ አሳሽ ከተረጋገጠውና በ{ending} ከሚያበቃው ቁጥር ትዕዛዝ አይቀበልም።' : '{shop} takes no orders from the number that ends in {ending}, which was confirmed in this browser.', { shop: mine.trade_name, ending: phone.slice(-4) });
  await guest.goto(`${BASE}/${lang}/p/${listed.product_slug}?variant=${listed.variant_id}`, { waitUntil: 'networkidle' });
  const room = main(guest).locator('[data-room]').first();
  await room.getByText(no).waitFor();
  expect(await room.locator('[data-confirm-number]').count() === 0, 'a button that would not help');
  await look(guest, 'buyer-product', lang, room);
  await done(asGuest('PUT', `/api/v1/cart/items/${listed.id}`, { quantity: 1 }), 'the cart');
  await guest.goto(`${BASE}/${lang}/cart`, { waitUntil: 'networkidle' });
  const inCart = main(guest).locator('[data-room]').first();
  await inCart.getByText(no).waitFor();
  expect(!(await main(guest).innerText()).includes(WORDS[lang].cart.problem_refused), 'the cart stops whoever sits at this browser');
  await look(guest, 'buyer-cart', lang, inCart);
  const typed = (number) => asGuest('POST', `/api/v1/checkout/guest/quote?lang=${lang}`, { guest: { ...who, phone: number }, deliveries });
  const refused = await typed(phone);
  expect(refused.status === 409 && refused.body.error.code === 'shop_takes_none_from_you', `with the refused number: ${refused.status}`);
  expect((await typed(`0944${RUN}`)).status === 200, 'somebody else at the same browser cannot order');
  await beside.goto(`${BASE}/${lang}/p/${listed.product_slug}?variant=${listed.variant_id}`, { waitUntil: 'networkidle' });
  expect(await main(beside).locator('[data-room]').count() === 0, 'somebody else reads it too');
  // What is open goes on; and the shop takes orders from them again.
  await main(shop).getByRole('button', { name: r(lang).again }).first().tap();
  await main(shop).getByText(r(lang).againDone).first().waitFor();
  await guest.goto(`${BASE}/${lang}/cart`, { waitUntil: 'networkidle' });
  expect(!(await main(guest).innerText()).includes(no), 'the shop takes orders again, and the cart says no');
}
await shop.goto(`${BASE}/en${seller}/refused?order=${part.id}`, { waitUntil: 'networkidle' });
await main(shop).getByText(WORDS.en.report.buyer).tap();
await main(shop).locator('textarea[name=note]').fill(`Never took the goods (${RUN}, DEMO).`);
await main(shop).getByRole('button', { name: WORDS.en.report.send }).tap();
await says(shop, WORDS.en.report.thanks);
console.log('3 a shop takes no more orders from a buyer, takes it back, and reports them');

// 4. Only with a confirmed number, from a sum on.
for (const lang of LANGS) {
  await shop.goto(`${BASE}/${lang}${seller}/refused`, { waitUntil: 'networkidle' });
  const numbers = main(shop).locator('[aria-labelledby=numbers]');
  await numbers.getByLabel(r(lang).numberFrom).check();
  await numbers.locator('input[name=sum]').fill('1,000');
  await look(shop, 'shop-numbers', lang, numbers);
  await numbers.getByRole('button', { name: r(lang).numberSave }).tap();
  await numbers.getByText(r(lang).numberSaved).waitFor();
  await beside.goto(`${BASE}/${lang}/p/${listed.product_slug}?variant=${listed.variant_id}`, { waitUntil: 'networkidle' });
  const room = main(beside).locator('[data-room]').first();
  await room.locator('[data-confirm-number]').getByRole('link').waitFor();
  await look(beside, 'buyer-number', lang, room);
}
await confirms(beside);
await beside.reload({ waitUntil: 'networkidle' });
expect(await main(beside).locator('[data-room] [data-confirm-number]').count() === 0, 'the number is confirmed, and the page asks for it');
await done(asShop('PUT', `/api/v1${seller}/buyers-refused/confirmed-numbers`, { from_santim: null }), 'every order again');
console.log('4 only with a confirmed number: the product says so, and one press is enough');

// 5. Staff.
const staff = await open('staff');
const refusals = await signInStaff(staff, process.env.MARKX_DEMO_TOTP_SECRET);
for (const lang of LANGS) {
  await staff.goto(`${BASE}/${lang}/admin/reports?target_type=buyer`, { waitUntil: 'networkidle' });
  const row = main(staff).locator('li', { hasText: RUN });
  await row.getByRole('link', { name: new RegExp(placed.order_code) }).waitFor();
  await look(staff, 'staff-report', lang, row);
  await staff.goto(`${BASE}/${lang}/admin/shut-out`, { waitUntil: 'networkidle' });
  await main(staff).getByRole('heading', { level: 1, name: r(lang).staffTitle }).waitFor();
  await look(staff, 'staff-page', lang);
}
console.log('5 staff find the order of a reported buyer, and look at who was shut out');

for (const [page, paths] of [[visitor, [`/am/s/${STORE}`, `/am/p/${listed.product_slug}`, '/am/hidden']], [shop, [`/am${seller}/refused`, `/am${seller}/orders/${part.id}`]]]) {
  for (const path of paths) {
    const found = await weigh(browser, await page.context().storageState(), path);
    console.log(`  ${weightOf(found)}`);
    expect(found.all <= 210 && found.script <= 170, `too heavy: ${weightOf(found)}`);
  }
}
expect(same(LANGS, ['am', 'en']), 'both languages');
await done(asShop('POST', `/api/v1${seller}/orders/${part.id}/cancel`, { reason: 'The end of the journey (DEMO)' }).then((answer) => (answer.status === 404 || answer.status === 409 || answer.status === 422 ? { status: 200, body: {} } : answer)), 'the end');
nothingElseWentWrong([...Array.from({ length: refusals }, () => ['staff', 401]), ['guest', 409], ['guest', 409]]);
await browser.close();
console.log('saying no: all steps passed');
