// What is wrong stands at the field itself, in both languages, and the page goes there (D-211), on a 360-pixel
// phone in a real browser against a running API (8000) and web app (3000) with scripts/seed_demo.py (DEMO data):
//
//   MARKX_DEMO_TOTP_SECRET=… node e2e/at-the-field.mjs [screenshot-folder] [only-these-pages]
//
// It opens the pages of buyers, of people without an account, of shops and of riders, and there every form. Each
// form is filled in as it should be, and then one field after the other is made wrong, each in every way that it
// can be (empty, too short, too long, no number, no telephone number), and the form is sent. Each time the words
// must stand at that very field, in the language of the page, a screen reader must hear them there, and the page
// must have gone there. What a form lets through although it is wrong is named too. Then come the cases in which
// the words stood at a wrong field, stayed too long or did not come at all.
//
// The pages are a list, by hand: a new page or a form behind a button has to be written here. A page on which the
// journey finds nothing to fill in makes it fail, unless the list says why. Three forms are looked at where
// they belong: a draft in posts.mjs, a bill in shop-pays-its-bill.mjs, an invitation in team-invitation.mjs.
import { randomInt } from 'node:crypto';
import { createRequire } from 'node:module';

import { messages } from './name.mjs';
import { accessible, BASE, caller, expect, PHONE, same, SHOPS, signIn, watch } from './phone.mjs';
import { choosePlace } from './place.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const [, , shots, only] = process.argv;
const RUN = randomInt(1e5, 1e6);
const browser = await chromium.launch();
const open = async (who) => {
  const page = await (await browser.newContext({ ...PHONE, ...(shots ? { deviceScaleFactor: 2 } : {}) })).newPage();
  page.setDefaultTimeout(12_000);
  watch(page, who);
  return page;
};
const ok = async (answer, what) => {
  const { status, body } = await answer;
  expect(status >= 200 && status < 300, `${what}: ${status} ${JSON.stringify(body)}`);
  return body;
};

/** In the page: every form, its fields, and what each of them can have wrong. Nothing is sent here. */
const formsOf = async (page, root) => {
  // What is folded away comes only when it is opened.
  await page.evaluate(() => { for (const fold of document.querySelectorAll('main details')) fold.open = true; });
  await page.waitForLoadState('networkidle');
  return page.evaluate((whole) => {
  const seen = (one) => one.getClientRects().length > 0 && getComputedStyle(one).visibility !== 'hidden';
  return [...document.querySelectorAll(whole ? 'main' : 'main form')].map((form, at) => {
    form.dataset.look = `${at}`;
    const fields = [...form.querySelectorAll('input:not([type=hidden]), textarea, select')].filter((one) => seen(one) && !one.disabled && !one.readOnly);
    return {
      at, get: (form.getAttribute('method') ?? '').toLowerCase() === 'get' || form.getAttribute('role') === 'search',
      sends: whole || [...form.querySelectorAll('button')].some((one) => one.type === 'submit' && seen(one)),
      fields: fields.map((one, n) => {
        one.dataset.lookField = `${at}-${n}`;
        const words = (one.labels?.[0]?.innerText || one.getAttribute('aria-label') || one.name || '').split('\n')[0];
        return { n, tag: one.tagName, type: one.type, name: one.name, words, required: one.required, helps: one.dataset.field === 'choices', min: one.min, max: one.max, least: one.minLength, most: one.maxLength, value: one.value };
      }),
    };
  });
  }, Boolean(root));
};

/** A photo of two by two dots. */
const PHOTO = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAEElEQVR4nGP4z8AARAwQCgAf7gP9i18U1AAAAABJRU5ErkJggg==', 'base64');
const soon = new Date(Date.now() + 5 * 864e5).toISOString().slice(0, 10);
const required_ = ({ required }) => required;
/** What would be right in a field. */
const right = ({ type, tag, name, words, min, value, required }) => {
  if (!required && name !== 'tin') return null; // it may stay empty; a business needs its tax number
  if (value && type !== 'password') return null; // it stands there already
  if (tag === 'SELECT' || ['checkbox', 'radio', 'file'].includes(type)) return null;
  if (type === 'tel' || /phone|telebirr|account_number/i.test(name)) return '0911 234 567';
  if (/code/i.test(name)) return '12345678';
  if (/slug|link_name/i.test(name)) return `made-up-${RUN}`;
  if (/tin/i.test(name)) return '0000000009';
  if (type === 'email') return `demo-${RUN}@example.com`;
  if (type === 'date') return soon;
  if (type === 'number') return String(Math.max(Number(min) || 0, 1));
  if (type === 'url') return 'https://example.com/file.pdf';
  if (type === 'password') return 'a long one indeed 7';
  if (/price|birr|amount|fee|ብር|ዋጋ/i.test(`${name} ${words}`)) return '500';
  return 'Made up for the demo';
};
/** What would be wrong in it, each once. */
const wrongs = ({ type, tag, required, least, name, words, helps }) => {
  if (helps) return []; // a word for the list above it, which is never sent itself
  if (['checkbox', 'radio', 'file'].includes(type)) return [];
  if (tag === 'SELECT') return required ? [['empty', '']] : [];
  const all = required ? [['empty', '']] : [];
  if (type === 'tel' || /^phone|contact_phone/.test(name)) return [...all, ['no number', '12'], ['another number', '0111 23 45 67 8']];
  if (type === 'email') return [...all, ['no address', 'nobody']];
  if (type === 'date' || type === 'time') return all;
  if (type === 'number') return [...all, ['less than nothing', '-7']];
  if (/price|\bbirr|amount|ብር|ዋጋ/i.test(`${name} ${words}`) && type === 'text') return [...all, ['two meanings', '1.50,0']];
  if (least > 1) all.push(['too short', 'x']);
  // The name of a shop is asked for while it is typed, in an address.
  return [...all, ['too long', 'long '.repeat(name === 'trade_name' ? 60 : 2400)]];
};
/** As somebody types it, but past the length at which the browser stops. */
const put = (page, form, field, value) => page.evaluate(([look, text]) => {
  const one = document.querySelector(`[data-look-field="${look}"]`);
  const kind = one.tagName === 'SELECT' ? HTMLSelectElement : one.tagName === 'TEXTAREA' ? HTMLTextAreaElement : HTMLInputElement;
  Object.getOwnPropertyDescriptor(kind.prototype, 'value').set.call(one, text);
  one.dispatchEvent(new Event('input', { bubbles: true }));
  one.dispatchEvent(new Event('change', { bubbles: true }));
  one.blur();
}, [`${form.at}-${field.n}`, value]);

/** What stands at a field now, and where the page is. */
const at = (page, form, field) => page.evaluate((look) => {
  const one = document.querySelector(`[data-look-field="${look}"]`);
  if (!one) return { gone: true };
  const box = one.getBoundingClientRect();
  const said = (one.getAttribute('aria-describedby') ?? '').split(' ').map((id) => document.getElementById(id)).filter((p) => p && (p.hasAttribute('data-said-at-the-field') || p.hasAttribute('data-birr-problem'))).map((p) => p.textContent).join(' ');
  const where = [...document.querySelectorAll('[data-said-at-the-field]')].map((p) => document.querySelector(`[aria-describedby~="${p.id}"]`)?.name ?? '?').join();
  return { said, where, invalid: one.getAttribute('aria-invalid') === 'true', here: document.activeElement === one, inSight: box.top >= 0 && box.bottom <= innerHeight };
}, `${form.at}-${field.n}`);

const AMHARIC = /[\u1200-\u135a]/;
const failures = [];
const passed = [];
const seen = [];
let tried = 0;

/** One page of somebody, every form on it. `skip`: forms that are no forms for somebody to fill in. */
async function look(page, who, path, { before, name, at: at_, button: pressed_, keeps, none } = {}) {
  if (only && !only.split(',').some((one) => `${who} ${path}`.includes(one))) return;
  for (const lang of ['am', 'en']) {
    const go = async () => {
      // What the browser kept of the wrong things before; but the rider's page keeps its link there.
      if (!keeps) await page.evaluate(() => { localStorage.clear(); sessionStorage.clear(); }).catch(() => undefined);
      await page.goto(`${BASE}/${lang}${path}`);
      await page.waitForLoadState('networkidle');
      await before?.(lang);
    };
    await go();
    const every = await formsOf(page, pressed_);
    const forms = every.filter((form) => !form.get && form.sends && form.fields.some((field) => wrongs(field).length));
    // A page on which it finds nothing to fill in is no proof: that is said here, with the reason, or it is wrong.
    if (Boolean(none) === forms.length > 0) failures.push(`${who}, ${path} (${lang}): ${forms.length} forms with something to fill in${none ? `, though "${none}"` : ''}`);
    seen.push(`${who} ${path} (${lang})${none ? `, ${none}` : ''}: ${forms.length} forms, ${forms.reduce((n, form) => n + form.fields.filter((field) => wrongs(field).length).length, 0)} fields`);
    for (const form of forms) {
      for (const field of form.fields) {
        for (const [what, value] of wrongs(field)) {
          const title = `${who}, ${path} (${lang}), form ${form.at + 1}, "${field.words || field.name}", ${what}`;
          tried += 1;
          const sent = [];
          const note = (request) => { if (!['GET', 'HEAD'].includes(request.method()) && request.url().includes('/api/v1/')) sent.push(`${request.method()} ${new URL(request.url()).pathname}`); };
          const noted = (answer) => { if (answer.status() >= 400 && answer.url().includes('/api/v1/')) sent.push(String(answer.status())); };
          page.on('request', note);
          page.on('response', noted);
          for (const other of form.fields) {
            if (other.type === 'file' && other.required) await page.locator(`[data-look-field="${form.at}-${other.n}"]`).setInputFiles({ name: 'photo.png', mimeType: 'image/png', buffer: PHOTO });
            const good = other.n === field.n ? null : right(other);
            if (good !== null) await put(page, form, other, good);
            if (other.tag === 'SELECT' && !other.value && other.n !== field.n) await page.evaluate((look_) => {
              const one = document.querySelector(`[data-look-field="${look_}"]`);
              const first = [...one.options].find((option) => option.value && !option.disabled);
              if (first) { one.value = first.value; one.dispatchEvent(new Event('change', { bubbles: true })); }
            }, `${form.at}-${other.n}`);
            if (other.type === 'radio' && other.required) await page.evaluate((look_) => { const one = document.querySelector(`[data-look-field="${look_}"]`); if (!document.querySelector(`input[name="${one.name}"]:checked`)) one.click(); }, `${form.at}-${other.n}`);
            if (other.type === 'checkbox' && other.required) await page.evaluate((look_) => { const one = document.querySelector(`[data-look-field="${look_}"]`); if (!one.checked) one.click(); }, `${form.at}-${other.n}`);
          }
          await put(page, form, field, value);
          // How many (D-215): what is no number goes back to what stood there as soon as the field is left, so
          // nothing wrong is ever sent, and there is nothing to say.
          const many = page.locator(`[data-quantity] [data-look-field="${form.at}-${field.n}"]`);
          if (await many.count()) {
            await many.focus();
            await many.blur();
            await page.waitForTimeout(100);
            const stands = await many.inputValue();
            page.off('request', note);
            page.off('response', noted);
            if (stands === field.value && /^[1-9]\d{0,2}$/.test(stands) && !sent.length) passed.push(title);
            else failures.push(`${title}: ${JSON.stringify({ stands, before: field.value, sent })}`);
            continue;
          }
          const button = pressed_ ? page.getByRole('main').getByRole('button', { name: pressed_[lang], exact: true }).first() : page.locator(`form[data-look="${form.at}"] button[type=submit], form[data-look="${form.at}"] button:not([type])`).first();
          await button.waitFor({ timeout: 6_000 }).catch(() => undefined);
          let pressed = false;
          for (let n = 0; n < 40 && !pressed; n += 1) {
            pressed = await button.isEnabled({ timeout: 200 }).catch(() => false);
            if (!pressed) await page.waitForTimeout(100);
          }
          if (pressed) await button.click({ timeout: 4_000 }).catch(() => undefined);
          let now = await at(page, form, field);
          for (let n = 0; n < 30 && !now.said && !now.gone; n += 1) {
            await page.waitForTimeout(100);
            now = await at(page, form, field);
          }
          // The page goes there when it has heard all that is wrong, and it moves there: it does not jump.
          for (let n = 0; n < 15 && now.said && !(now.inSight && now.here); n += 1) {
            await page.waitForTimeout(100);
            now = await at(page, form, field);
          }
          page.off('request', note);
          page.off('response', noted);
          if (now.said && now.said !== 'undefined' && (lang === 'en' || AMHARIC.test(now.said)) && now.invalid && (now.here || !pressed) && (now.inSight || !pressed)) {
            passed.push(title);
            if (shots && name && (!at_ || field.name === at_) && !page.shot?.[`${name}-${lang}`]) {
              page.shot = { ...page.shot, [`${name}-${lang}`]: true };
              for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
                await page.setViewportSize(size);
                await page.locator(`[data-look-field="${form.at}-${field.n}"]`).evaluate((element) => element.scrollIntoView({ block: 'center' }));
                await page.waitForTimeout(200);
                await page.screenshot({ path: `${shots}/at-the-field-${name}-${device}-${lang}.png` });
              }
              await accessible(page, `${name} (${lang})`);
            }
          } else failures.push(`${title}: ${JSON.stringify({ ...now, pressed, sent })}`);
          // What stood there stands there again: only one field is wrong at a time.
          if (!now.gone && field.tag !== 'SELECT' && !required_(field)) await put(page, form, field, field.value);
          // Anew only where the page is another one now: then something was let through.
          if (now.gone || sent.length > 1) {
            await go();
            await formsOf(page, pressed_);
          } else if (form.fields.length > 1 || field.value) await put(page, form, field, field.value || right({ ...field, value: '' }) || '');
        }
      }
    }
  }
}

// -- people without an account ------------------------------------------------------------------------
const guest = await open('a visitor');
await guest.goto(`${BASE}/en`);
const asGuest = caller(guest);
const found = await ok(asGuest('GET', '/api/v1/search?lang=en&limit=20'), 'the goods');
const product = found.results.find((one) => one.in_stock) ?? found.results[0];
const offers = await ok(asGuest('GET', `/api/v1/catalog/products/${product.slug ?? product.product_slug}/offers?lang=en`), 'its offers');
const offer = offers.offers.find((one) => one.available !== 0) ?? offers.offers[0];
const slug = product.slug ?? product.product_slug;
await ok(asGuest('PUT', `/api/v1/cart/items/${offer.id ?? offer.offer_id}`, { quantity: 1 }), 'into the cart');
await look(guest, 'visitor', '/sign-in', { name: 'sign-in' });
await look(guest, 'visitor', '/register');
await look(guest, 'visitor', '/forgot-password');
await look(guest, 'visitor', '/lost-order', (await guest.request.get(`${BASE}/en/lost-order`).then((page) => page.text())).includes('id="lost-email"') ? {} : { none: 'it asks for something only where MarkX can send emails' });
await look(guest, 'visitor', '/ask');
const WORDS = { en: messages('en'), am: messages('am') };
const bole = (page) => async () => { await choosePlace(page.getByRole('main'), 'Bole'); };
await look(guest, 'visitor', '/checkout/guest', { name: 'guest', at: 'phone2', before: bole(guest), button: { en: WORDS.en.checkout.review, am: WORDS.am.checkout.review } });
await look(guest, 'visitor', `/p/${slug}`);

// -- a buyer -----------------------------------------------------------------------------------------------
const buyer = await open('a buyer');
await buyer.goto(`${BASE}/en/sign-in`);
await signIn(buyer, `09${10_000_000 + randomInt(8e7)}`);
await buyer.waitForURL((url) => !url.pathname.includes('sign-in'));
const asBuyer = caller(buyer);
await ok(asBuyer('PUT', `/api/v1/cart/items/${offer.id ?? offer.offer_id}`, { quantity: 1 }), 'into the cart');
await look(buyer, 'buyer', '/account?show=addresses', { before: bole(buyer) });
await look(buyer, 'buyer', '/account?show=profile');
await look(buyer, 'buyer', '/account?show=security');
await look(buyer, 'buyer', '/checkout', { name: 'address', at: 'phone2', before: bole(buyer) });
await look(buyer, 'buyer', `/p/${slug}`);
await look(buyer, 'buyer', '/delete-account', { none: 'nothing is typed there' });
const press = (page, words) => async (lang) => {
  const button = page.getByRole('main').getByRole('button', { name: words(WORDS[lang]), exact: true }).first();
  await button.waitFor();
  await button.tap();
};
await look(buyer, 'buyer', `/p/${slug}`, { before: press(buyer, (t) => t.questions.ask) });
const orders = await ok(asBuyer('GET', '/api/v1/me/orders?lang=en'), 'the orders');
for (const order of (orders.orders ?? orders).slice(0, 3)) await look(buyer, 'buyer', `/orders/${order.id}`);

// -- a shop -----------------------------------------------------------------------------------------------------
const shop = await open('a shop');
await shop.goto(`${BASE}/en/sign-in`);
await signIn(shop, SHOPS['merkato-mobile']);
await shop.waitForURL((url) => !url.pathname.includes('sign-in'));
const asShop = caller(shop);
const id = (await ok(asShop('GET', '/api/v1/me'), 'the shop')).sellers.find((one) => one.store_slug === 'merkato-mobile').seller_id;
const own = (await ok(asShop('GET', `/api/v1/seller/${id}/listings?lang=en`), 'its own products')).find((one) => one.status === 'approved' && !one.digital_delivery);
const parts = await ok(asShop('GET', `/api/v1/seller/${id}/orders?lang=en`), 'its orders');
// -- an order, from the shop's answer to the review: the rider's page, a problem, a review ---------------------
const its = await ok(asShop('GET', `/api/v1/seller/${id}/offers?lang=en&limit=50`), 'its offers');
const line = its.find((one) => one.status === 'active' && one.delivers_by_seller_rider && one.available > 2 && !one.digital_delivery && one.made_to_order_days === null && one.price_santim < 2_500_000);
expect(line, 'the demo shop has nothing that this journey can order');
for (const { offer_id } of (await ok(asBuyer('GET', '/api/v1/cart?lang=en'), 'the cart')).groups.flatMap((group) => group.items)) await asBuyer('DELETE', `/api/v1/cart/items/${offer_id}`);
await ok(asBuyer('PUT', `/api/v1/cart/items/${line.id}`, { quantity: 1 }), 'the cart');
const area = (await ok(asBuyer('GET', '/api/v1/delivery/zones'), 'the places')).find((one) => one.code === 'bole').areas[0];
const address = await ok(asBuyer('POST', '/api/v1/me/addresses', { recipient_name: 'Demo Buyer', phone: '0911234567', delivery_area_id: area.id, landmark: 'The green gate' }), 'the address');
const deliveries = [{ store_slug: 'merkato-mobile', method: 'seller_rider' }];
const quote = await ok(asBuyer('POST', '/api/v1/checkout/quote?lang=en', { address_id: address.id, deliveries }), 'the quote');
const order = await ok(asBuyer('POST', '/api/v1/checkout?lang=en', { address_id: address.id, deliveries, payment_method: 'cash', expected_total_santim: quote.grand_total_santim, idempotency_key: `journey-at-the-field-${RUN}` }), 'the order');
const part = order.seller_orders[0].id;
const step = (name, body = {}) => ok(asShop('POST', `/api/v1/seller/${id}/orders/${part}/${name}`, body), name);
await look(shop, 'shop', `/seller/${id}/orders/${part}`, { before: press(shop, (t) => t.seller.decline) });
for (const name of ['confirm', 'ready']) await step(name);
await look(shop, 'shop', `/seller/${id}/orders/${part}`, { name: 'dispatch', before: press(shop, (t) => t.seller.dispatch) });
await step('dispatch', { rider_name: 'Demo Rider', rider_phone: '0922000000' });
const send_ = (page, name) => page.getByRole('main').getByRole('button', { name, exact: true }).first().tap();
const rider = await open('the rider');
const { url } = await ok(asShop('POST', `/api/v1/seller/${id}/orders/${part}/rider-link`, {}), "the rider's link");
await rider.goto(url.replace(/^https?:\/\/[^/]+/, BASE));
await rider.locator('[data-rider=open]').waitFor();
await look(rider, 'rider', '/rider', { name: 'rider', keeps: true, before: () => rider.locator('input[name=code]').waitFor() });
await rider.goto(`${BASE}/en/rider`);
await send_(rider, WORDS.en.rider.didNotWork);
await send_(rider, WORDS.en.rider.sendWhy);
await rider.locator('[data-said-at-the-field]').waitFor();
await rider.locator('input[name=reason]').nth(2).check();
await rider.waitForTimeout(150);
expect(!(await rider.locator('[data-said-at-the-field]').count()), 'the third of several is chosen, and the words at the first stay');
await step('handover', { code: (await ok(asBuyer('GET', `/api/v1/me/orders/${order.id}`), 'the order')).seller_orders[0].handover_code });
await look(buyer, 'buyer', `/orders/${order.id}`, { name: 'problem', before: press(buyer, (t) => t.orders.problem) });
await ok(asBuyer('POST', `/api/v1/me/orders/${order.id}/seller-orders/${part}/confirm-received`), 'received');
await look(buyer, 'buyer', '/reviews', { name: 'review' });
const bought = order.seller_orders[0].items[0].id;
await ok(asBuyer('POST', `/api/v1/me/orders/${order.id}/items/${bought}/review`, { product_rating: 4, seller_rating: 4, body: 'It is as the page says.' }), 'a review');

// -- the other pages of the shop, and somebody who applies for one ------------------------------------------------
await look(shop, 'shop', `/seller/${id}/listings/new`, { name: 'product' });
if (own) await look(shop, 'shop', `/seller/${id}/listings/${own.product_id}`);
const chosen = (page, name, value) => page.getByRole('main').locator(`input[name=${name}][value=${value}]`).check();
const theSizes = async (lang, words = ['S', 'M']) => {
  const sizes = shop.locator('[data-sizes]');
  await sizes.getByRole('radio', { name: WORDS[lang].sizes.yes, exact: true }).check();
  for (const word of words) await sizes.getByText(word, { exact: true }).tap();
};
await look(shop, 'shop', `/seller/${id}/listings/new`, { before: async (lang) => {
  await theSizes(lang);
  const numbers = shop.locator('[data-counts] li input[type=number]');
  for (let n = 0; n < 2; n += 1) await numbers.nth(n).fill('3');
} });
await look(shop, 'shop', `/seller/${id}/listings/new`, { before: () => chosen(shop, 'sold', 'made_to_order') });
await look(shop, 'shop', `/seller/${id}/listings/new`, { before: () => chosen(shop, 'selling', 'digital') });
await ok(asBuyer('POST', `/api/v1/catalog/products/${line.product_slug}/questions`, { store_slug: 'merkato-mobile', question: 'Is it there today?', idempotency_key: `journey-at-the-field-${RUN}` }), 'a question');
for (const page of ['offers', 'store', 'hours', 'payout', 'buyers-pay', 'team', 'questions', 'legal', 'reviews']) await look(shop, 'shop', `/seller/${id}/${page}`);
await look(shop, 'shop', `/seller/${id}/refused`, { before: () => chosen(shop, 'when', 'sum') });
await look(shop, 'shop', `/seller/${id}/documents`, { none: 'photos only' });
await look(shop, 'shop', `/seller/${id}/posts`, { none: 'without a draft; posts.mjs looks at one' });
await look(shop, 'shop', `/seller/${id}/delivery`, { before: async (lang) => {
  await chosen(shop, 'own', 'shop');
  await chosen(shop, 'other', 'all');
  const w = WORDS[lang].sending;
  for (const region of [3, 4]) {
    await shop.getByRole('button', { name: w.addRegion, exact: true }).tap();
    await shop.getByRole('main').locator('select').selectOption({ index: region });
  }
} });
// What other journeys left open, by what the shop can press there: each form comes with its button. One that is
// accepted has only "packed", with nothing to fill in.
const opens = (status, lang) => { const s = WORDS[lang].seller; return { placed: [s.decline], confirmed: [], ready: [s.dispatch, s.sendFar, s.handover], out_for_delivery: [s.handover] }[status]; };
for (const status of ['placed', 'confirmed', 'ready', 'out_for_delivery']) {
  const part = (parts.items ?? parts).find((one) => one.status === status);
  if (!part) continue;
  await look(shop, 'shop', `/seller/${id}/orders/${part.id ?? part.seller_order_id}`, status === 'confirmed' ? { none: `${status}: nothing is typed there` } : { before: async (lang) => {
    const names = opens(status, lang);
    const button = shop.getByRole('main').getByRole('button').filter({ hasText: new RegExp(`^(?:${names.join('|')})$`) }).first();
    await button.waitFor();
    await button.tap();
  } });
}
const applicant = await open('somebody who applies');
await applicant.goto(`${BASE}/en/sign-in`);
await signIn(applicant, `09${10_000_000 + randomInt(8e7)}`);
await applicant.waitForURL((url) => !url.pathname.includes('sign-in'));
await look(applicant, 'applicant', '/seller', { before: async () => { await choosePlace(applicant.getByRole('main'), 'Bahir Dar'); } });

for (const one of seen) console.log(`  ${one.replace(/[0-9a-f-]{36}/g, '…')}`);
console.log(`${passed.length} of ${tried} wrong fields say so where they are`);
for (const one of failures) console.log(`  MISSING ${one.slice(0, 420)}`);

// -- where the words stand, and when they go ------------------------------------------------------------------------
/** Each of these happened to somebody who looked at this part before it was merged. */
const words = (page) => page.evaluate(() => [...document.querySelectorAll('[data-said-at-the-field]')].map((said) => {
  const field = document.querySelector(`[aria-describedby~="${said.id}"]`);
  return { said: said.textContent, at: field?.dataset.field ?? field?.name ?? null, loud: said.getAttribute('role') === 'alert', here: document.activeElement === field };
}));
const one = async (page, what, at_, text, there = true) => {
  await page.locator('[data-said-at-the-field]').first().waitFor().catch(() => undefined);
  const now = await words(page);
  expect(now.length === 1 && now[0].at === at_ && (!text || now[0].said === text) && now[0].here === there, `${what}: ${JSON.stringify(now)}`);
};
const none_ = async (page, what) => {
  await page.waitForTimeout(150);
  expect(!(await words(page)).length, `${what}: ${JSON.stringify(await words(page))}`);
};
const t = WORDS.en;
const send = send_;
const product_ = async (more) => {
  await shop.evaluate(() => { localStorage.clear(); sessionStorage.clear(); });
  await shop.goto(`${BASE}/en/seller/${id}/listings/new`);
  await shop.waitForLoadState('networkidle');
  const form = shop.getByRole('main');
  await form.locator('input[name=photos]').first().setInputFiles({ name: 'photo.png', mimeType: 'image/png', buffer: PHOTO });
  for (const [name, value] of Object.entries({ title_en: 'Made up for the demo', description_en: 'Made up for the demo', price: '500', ...more })) if (value !== null) await form.locator(`[name=${name}]`).fill(value);
  await form.locator('select[name=category_id]').selectOption({ index: 1 });
  await form.locator('input[name=banned]').check();
};
const up = () => shop.getByRole('main').locator('form button[type=submit]').last().tap();
await product_({ quantity: '' });
await up();
await one(shop, 'the number of pieces is missing', 'quantity', t.atField.missing);
await chosen(shop, 'sold', 'made_to_order');
await none_(shop, 'the field is gone, and its words are not');
await product_({ quantity: '3', description_en: 'A pistol for children' });
await up();
await one(shop, 'a word that is never sold, in the description', 'description_en', t.apiErrors.restricted_goods);
await product_({});
await theSizes('en', []);
await up();
await one(shop, 'yes, it comes in sizes, and none is chosen', 'choices', t.apiErrors.choices_missing);
await shop.locator('[data-sizes]').getByText('M', { exact: true }).tap();
await none_(shop, 'a size is chosen now');
await product_({});
await theSizes('en', ['S']);
await shop.locator('[data-field="choices"]').fill('pistol');
await send(shop, t.sizes.add);
for (const n of [0, 1]) await shop.locator('[data-counts] li input[type=number]').nth(n).fill('1');
await up();
await one(shop, 'a size that is never sold', 'choices', t.apiErrors.restricted_goods);
await shop.locator('[data-sizes]').getByText('pistol', { exact: true }).first().tap();
await none_(shop, 'that size is taken out again');
await product_({});
await theSizes('en', ['XS', 'S', 'M', 'L', 'XL', 'XXL', 'XXXL', '36', '37', '38', '39', '40', '41', '42', '43', '44']);
await shop.locator('[data-sizes]').getByRole('checkbox', { name: t.sizes.colour, exact: true }).check();
for (const colour of ['black', 'white', 'red', 'blue']) await shop.locator('[data-sizes]').getByText(t.sizes[`colour_${colour}`], { exact: true }).tap();
await shop.locator('[data-counts] input[type=number]').first().fill('1');
await send(shop, t.sizes.put);
await up();
await one(shop, 'more than sixty choices', 'choices', t.apiErrors.choices_too_many);

await shop.goto(`${BASE}/en/seller/${id}/delivery`);
await shop.waitForLoadState('networkidle');
await chosen(shop, 'own', 'none');
await chosen(shop, 'other', 'some');
for (const region of [3, 4]) {
  await send(shop, t.sending.addRegion);
  await shop.getByRole('main').locator('select').selectOption({ index: region });
}
const rows = await shop.locator('[data-place]').count();
for (let n = 0; n < rows; n += 1) await shop.locator(`[data-field="prices.${n}.fee_santim"]`).fill(n === rows - 1 ? '90,000,000' : '100').catch(() => undefined);
await send(shop, t.sending.save);
await shop.waitForFunction((field) => document.activeElement?.dataset.field === field, `prices.${rows - 1}.fee_santim`).catch(() => undefined);
const dear = await shop.evaluate(() => ({ at: document.activeElement?.dataset.field, said: (document.activeElement?.getAttribute('aria-describedby') ?? '').split(' ').map((one) => document.getElementById(one)?.textContent).join(' ') }));
expect(dear.at === `prices.${rows - 1}.fee_santim` && dear.said.length > 10, `a price of a delivery that is too high: ${JSON.stringify(dear)}`);

await shop.goto(`${BASE}/en/seller/${id}/hours`);
await shop.waitForLoadState('networkidle');
await shop.locator('[data-field="week.2.open"]').fill('18:00');
await shop.locator('[data-field="week.2.close"]').fill('09:00');
await send(shop, t.hours.save);
await one(shop, 'a day that ends before it begins', 'week.2.close', t.apiErrors.hours_end_before_begin);
await shop.locator('[data-field="week.2.open"]').fill('08:00');
await none_(shop, 'the day begins earlier now');
for (const end of ['open', 'close']) await shop.locator(`[data-field="week.2.${end}"]`).fill('');
await send(shop, t.hours.save);
await shop.locator('[data-said-at-the-field]').nth(1).waitFor();
await shop.locator('[data-field="week.2.open"]').fill('08:00');
await one(shop, 'the other time of the day is still empty', 'week.2.close', t.atField.missing, false);

// Who stands in the only wrong field hears it: nobody goes there.
await guest.goto(`${BASE}/en/ask`);
await guest.waitForLoadState('networkidle');
const asked = guest.getByRole('main').locator('input[name=phone]');
await guest.getByRole('main').locator('input[name=query]').fill('A lamp');
await asked.fill('12');
await asked.press('Enter');
await guest.locator('[data-said-at-the-field]').waitFor();
expect(same((await words(guest)).map(({ loud, here }) => [loud, here]), [[true, true]]), `Enter in the wrong field: ${JSON.stringify(await words(guest))}`);

// On a slow phone somebody presses again while the words are on their way; or puts it right meanwhile.
await guest.reload();
await guest.waitForLoadState('networkidle');
let go_;
let gate;
const shut = () => { gate = new Promise((done) => { go_ = done; }); };
shut();
await guest.route('**/field-words/**', async (route) => { await gate; await route.continue(); });
const query = guest.getByRole('main').locator('input[name=query]');
await query.fill('');
const sendIt = guest.getByRole('main').locator('form:has(input[name=query]) button[type=submit]');
for (let n = 0; n < 3; n += 1) await sendIt.tap();
await query.fill('A lamp');
go_();
await guest.waitForTimeout(600);
await none_(guest, 'it was put right while the words were on their way');
await guest.reload();
await guest.waitForLoadState('networkidle');
shut();
await query.fill('');
for (let n = 0; n < 3; n += 1) {
  await sendIt.tap();
  await guest.waitForTimeout(100);
}
go_();
await guest.waitForTimeout(600);
await one(guest, 'pressed three times, and the words came then', 'query', t.atField.missing);

// The same for what the API refused: the price is put right while the words are on their way (D-215). Said
// afterwards they would be wrong, and would go with the next tap, which then lands beside its button.
shut();
await shop.route('**/field-words/**', async (route) => { await gate; await route.continue(); });
for (const right of [true, false]) {
  await shop.goto(`${BASE}/en/seller/${id}/delivery`);
  await shop.waitForLoadState('networkidle');
  await chosen(shop, 'own', 'none');
  await chosen(shop, 'other', 'all');
  const price = shop.locator('[data-field="others.fee_santim"]');
  await price.fill('90,000');
  await shop.locator('[data-field="others.days"]').fill('4');
  await send(shop, t.sending.save);
  await shop.getByRole('main').getByRole('alert').first().waitFor();
  if (right) await price.fill('250');
  // The sentence of the form itself stands at the field too while the price is too high.
  await shop.evaluate(() => document.querySelectorAll('[data-birr-problem]').forEach((one) => one.removeAttribute('data-birr-problem')));
  go_();
  await shop.waitForTimeout(600);
  const said = await shop.locator('[data-said-at-the-field]').count();
  expect(said === (right ? 0 : 1), `the words came after the price was ${right ? 'put right' : 'left as it was'}: ${said} at the field`);
  shut();
}
go_();
await shop.unroute('**/field-words/**');

// What was typed for a product comes back with "back", also where the browser brings a part of it by itself.
await product_({ quantity: '7' });
await shop.waitForTimeout(400);
await shop.goto(`${BASE}/en/help`);
await shop.goBack();
await shop.waitForLoadState('networkidle');
await shop.waitForTimeout(500);
const back = await shop.getByRole('main').evaluate((part) => ['title_en', 'description_en', 'price', 'quantity'].map((name) => part.querySelector(`[name=${name}]`)?.value));
expect(same(back, ['Made up for the demo', 'Made up for the demo', '500', '7']), `after "back": ${JSON.stringify(back)}`);

await browser.close();
expect(!failures.length, `${failures.length} wrong fields without their words`);
console.log('at the field ok');
