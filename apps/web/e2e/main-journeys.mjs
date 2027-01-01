// The main journeys, in one of three engines or on a small, slow phone (D-136), in
// a real browser against a running API (8000) and web app (3000) filled by
// scripts/seed_demo.py (DEMO data; the fake SMS sender; Telegram played by the
// journey with test-only values, nothing reaches Telegram):
//
//   MARKX_BROWSER=chromium|webkit|firefox  the engine: WebKit is what Safari and
//       every browser on an iPhone is made of. Default: chromium.
//   MARKX_PHONE=small-and-slow  320 pixels wide, a processor six times slower and
//       a slow 3G network (Chromium only: the others cannot be slowed down).
//   MARKX_TELEGRAM_WEBHOOK_SECRET=… MARKX_TELEGRAM_BOT_USERNAME=… \
//     node e2e/main-journeys.mjs [screenshot-folder]
//
// 1. Somebody makes an account with an email address, signs out and in again.
// 2. They look for a phone, put it in the cart, write their address and order it.
// 3. A guest does the same without an account.
// 4. The shop reads the order, accepts it, packs it, sends it with a rider and
//    types the code that the buyer reads on their own page.
// 5. Somebody signs in with Telegram: the number, the code, a new account.
// 6. They buy a digital item: where to pay, "I have paid", the shop records the
//    payment, and the key is there.
//
// Everything is done on the pages, as a person does it. On every page: nothing is
// wider than the screen, and on the small phone nothing is hard to press and no
// page takes longer than it may. What is pressed before a page's scripts have come
// is done when they have, with what was typed (an account, a phone in the cart, a
// shop that signs in with its number).
import { spawnSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { createRequire } from 'node:module';

import { BASE, caller, expect, fits, main, nothingElseWentWrong, SHOPS, watch } from './phone.mjs';
import { codeOf, signInBox, typeCode } from './telegram-code.mjs';
import { choosePlace } from './place.mjs';
import { SHORT } from './name.mjs';

const engines = createRequire(import.meta.url)('playwright');
const ENGINE = process.env.MARKX_BROWSER || 'chromium';
const SLOW = process.env.MARKX_PHONE === 'small-and-slow';
expect(['small-and-slow', 'ordinary', '', undefined].includes(process.env.MARKX_PHONE), `no such phone: ${process.env.MARKX_PHONE}`);
const API = process.env.MARKX_API_ORIGIN || 'http://127.0.0.1:8000';
const SECRET = process.env.MARKX_TELEGRAM_WEBHOOK_SECRET;
const BOT = process.env.MARKX_TELEGRAM_BOT_USERNAME;
const shots = process.argv[2];
expect(['chromium', 'webkit', 'firefox'].includes(ENGINE), `no such engine: ${ENGINE}`);
expect(!SLOW || ENGINE === 'chromium', 'only Chromium can be slowed down');
expect(SECRET && BOT, 'set MARKX_TELEGRAM_WEBHOOK_SECRET and MARKX_TELEGRAM_BOT_USERNAME to the API\'s test-only values');

// PROVISIONAL (P-136-1, D-136): the small, slow phone. The founder's own
// numbers where he gave them (320 pixels); the engineer's guess for the rest:
// Chromium's own "Slow 3G", and a processor six times slower than this machine's.
const NETWORK = { offline: false, latency: 400, downloadThroughput: 400 * 1024 / 8, uploadThroughput: 400 * 1024 / 8 };
const SLOWER = 6;
// PROVISIONAL (P-136-2): how long a page may take there until what the person came
// for is on the screen, and until it answers a press: the first time, and with the
// site's own files kept.
const FIRST_PAGE_MS = 15_000;
const NEXT_PAGE_MS = 8_000;
const PATIENCE = SLOW ? 60_000 : 30_000;

const RUN = `${randomInt(1e7, 1e8)}`;
const PASSWORD = 'a made-up journey password';
const KEY = `TEST-ONLY-${RUN}-KEY`;
const COVER = 'iVBORw0KGgoAAAANSUhEUgAAAHgAAABaCAIAAAD8YgW4AAAA4UlEQVR4nO3QQRHAIADAMEDIdCIRWVOx8liioNf57DP43rod8BdGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjL6p6AhINcwbMAAAAAElFTkSuQmCC';

/** Firefox knows no phone: there it is a window as wide as one, with a touch screen. */
const DEVICE = SLOW
  ? { viewport: { width: 320, height: 568 }, hasTouch: true, isMobile: true }
  : ENGINE === 'webkit' ? engines.devices['iPhone 13']
    : ENGINE === 'firefox' ? { viewport: { width: 360, height: 780 }, hasTouch: true }
      : { viewport: { width: 360, height: 780 }, hasTouch: true, isMobile: true };

const button = (part, name) => part.getByRole('button', { name, exact: true });
/** "Place order · ETB 12,400". */
const places = (page) => main(page).getByRole('button', { name: /^Place order/ });
const digits = (n) => Array.from({ length: n }, () => randomInt(10)).join('');
const slowest = [];
let number = 0;

/** On the slow phone: how long it took, and that it was not too long. */
function inTime(since, label, first) {
  if (!SLOW) return;
  const took = Date.now() - since;
  slowest.push([took, label]);
  expect(took <= (first ? FIRST_PAGE_MS : NEXT_PAGE_MS), `${label} took ${took} ms on the slow phone`);
}
/** What the person came for is on the screen. */
async function shows(page, what, label, { first = false, since = Date.now() } = {}) {
  await what.waitFor({ timeout: PATIENCE });
  inTime(since, label, first);
}

/** Nothing is wider than the screen, and nothing on it is hard to press: 44
 * pixels, but for a link inside a sentence (WCAG 2.5.8 excepts those). */
async function handy(page, label) {
  await fits(page, label);
  const small = await page.evaluate(() => {
    const found = [];
    for (const element of document.querySelectorAll('a[href], button, input, select, textarea, summary')) {
      if (element.type === 'hidden' || element.disabled || !element.checkVisibility?.({ visibilityProperty: true, opacityProperty: true })) continue;
      const target = element.matches('input[type=radio], input[type=checkbox]') ? element.closest('label') ?? element : element;
      if (target.tagName === 'A' && getComputedStyle(target).display === 'inline') continue;
      const { width, height, right, left } = target.getBoundingClientRect();
      if (width === 0 || height === 0 || right <= 0 || left >= innerWidth) continue;
      if (height < 43.5 || width < 43.5) found.push(`${target.tagName.toLowerCase()} "${(target.innerText || target.getAttribute('aria-label') || target.name || '').trim().slice(0, 40)}" ${Math.round(width)}x${Math.round(height)}`);
    }
    return found;
  });
  expect(small.length === 0, `${label}: too small to press: ${small.join(', ')}`);
  number += 1;
  if (shots) await page.screenshot({ path: `${shots}/${SLOW ? 'small' : ENGINE}-${String(number).padStart(2, '0')}-${label.replace(/\W+/g, '-')}.png` });
}

/** The page is there and its scripts are not yet, as on a slow phone: what `act`
 * presses then waits, marked, and is done once when they have come. */
async function beforeItAnswers(page, path, act) {
  let come;
  const scripts = new Promise((resolve) => { come = resolve; });
  let held = 0;
  const hold = async (route) => { held += 1; await scripts; await route.continue().catch(() => {}); };
  // The phone's own program (D-203) is put away for this one page: in WebKit the scripts of a page that
  // it looks after pass through it, where nothing can hold them back. The page brings it again.
  if (page.url().startsWith(BASE)) await page.evaluate(async () => { for (const one of (await navigator.serviceWorker?.getRegistrations()) ?? []) await one.unregister(); });
  await page.route('**/_next/static/**/*.js*', hold);
  await page.goto(`${BASE}${path}`, { waitUntil: 'commit' });
  await act();
  expect(held > 0, `no script of ${path} was held back, so nothing had to wait`);
  await page.locator('[data-early]').waitFor();
  // Somebody who listens is told that it waits (D-137).
  await page.locator('#early-said[aria-live=polite]', { hasText: /\S/ }).waitFor({ state: 'attached' });
  come();
  await page.locator('[data-early]').waitFor({ state: 'detached' });
  await page.locator('#early-said:empty').waitFor({ state: 'attached' });
  // What was pressed leads on to another page. The brake goes when nothing is on its way any more, and not in
  // the middle of it (D-211): once, on GitHub, the answer of that page never came to the browser.
  await page.waitForLoadState('networkidle', { timeout: PATIENCE }).catch(() => {});
  await page.unroute('**/_next/static/**/*.js*', hold);
}

const press = (what) => what.tap({ timeout: PATIENCE });
const texted = async (call, phone) => (await call('GET', `/api/v1/dev/sms-inbox?phone=${phone}`)).body.at(-1).text.match(/\b\d{6}\b/)[0];

let updateId = randomInt(1_000_000_000);
async function telegramSends(from, message) {
  const update = { update_id: ++updateId, message: { message_id: 1, date: Math.floor(Date.now() / 1000), from: { id: from, is_bot: false, first_name: 'Journey' }, chat: { id: from, type: 'private' }, ...message } };
  const answer = await fetch(`${API}/api/v1/telegram/webhook`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Telegram-Bot-Api-Secret-Token': SECRET }, body: JSON.stringify(update) });
  expect(answer.status === 200, `the webhook answered ${answer.status}`);
  return answer.json();
}

const browser = await engines[ENGINE].launch();
try {
  // `program`: whether the phone keeps the site's own program (D-203). Not where an answer is held back:
  // in WebKit it passes through that program, past what holds it.
  const open = async (who, { slow = SLOW, program = true } = {}) => {
    const page = await (await browser.newContext({ ...DEVICE, locale: 'en-GB', serviceWorkers: program ? 'allow' : 'block' })).newPage();
    page.setDefaultTimeout(PATIENCE);
    watch(page, who);
    if (slow) {
      const session = await page.context().newCDPSession(page);
      await session.send('Network.enable');
      await session.send('Network.emulateNetworkConditions', NETWORK);
      await session.send('Emulation.setCPUThrottlingRate', { rate: SLOWER });
    }
    return page;
  };
  /** A page opened by its address. */
  const go = async (page, path, what, label, options) => {
    const since = Date.now();
    await page.goto(`${BASE}${path}`, { waitUntil: 'commit' });
    await shows(page, what, label, { ...options, since });
    // Pressed before that it waits: `beforeItAnswers`.
    await page.waitForLoadState('load', { timeout: PATIENCE });
    inTime(since, `${label}, until it answers`, options?.first ?? false);
  };
  /** A page loaded again. */
  const again = async (page, what, label) => {
    const since = Date.now();
    await page.reload({ waitUntil: 'commit' });
    await shows(page, what, label, { since });
    await page.waitForLoadState('load', { timeout: PATIENCE });
  };
  /** A page opened by pressing something. */
  const follow = async (page, link, what, label) => {
    const since = Date.now();
    await press(link);
    await shows(page, what, label, { since });
  };
  /** From the home page to the cart, as somebody who looks for a phone. */
  const findsAPhone = async (page, first) => {
    await go(page, '/en', main(page).getByRole('heading').first(), 'the home page', { first });
    await handy(page, 'home');
    const field = page.getByRole('banner').locator('input[name=q]');
    await field.fill('tecno');
    const since = Date.now();
    await field.press('Enter');
    const found = main(page).getByRole('link', { name: /Tecno Spark 20/ }).first();
    await shows(page, found, 'the search', { since });
    await handy(page, 'search');
    // Of the shops that have it, one that brings it.
    const { offers } = (await caller(page)('GET', '/api/v1/catalog/products/tecno-spark-20/offers?zone=bole')).body;
    const brings = offers.find((offer) => offer.delivery_method === 'seller_rider' && offer.in_stock);
    expect(brings, 'no demo shop brings this phone');
    const add = button(main(page).locator('li', { hasText: brings.store_name }), 'Add to cart').first();
    await follow(page, found, add, 'the product');
    await handy(page, 'product');
    if (first) await beforeItAnswers(page, new URL(page.url()).pathname + new URL(page.url()).search, () => press(add));
    else await press(add);
    await main(page).getByText('Added to your cart').waitFor();
    await go(page, '/en/cart', main(page).getByRole('link', { name: 'Continue to checkout' }), 'the cart');
    await handy(page, 'cart');
  };
  const address = async (page, { phone, guest }) => {
    await page.locator('input[name=recipient]').fill(guest ? 'Demo Guest' : 'Demo Buyer');
    await page.locator('input[name=phone]').fill(phone);
    await choosePlace(page, 'Bole Medhanialem');
    await page.locator('input[name=landmark]').fill('Demo building, second floor');
  };

  // 1. An account with an email address: made, signed out, signed in again.
  const buyer = await open('the buyer');
  const email = `main.${ENGINE}.${RUN}@example.com`;
  await go(buyer, '/en/register', button(main(buyer), 'Create account'), 'making an account', { first: true });
  await handy(buyer, 'register');
  await beforeItAnswers(buyer, '/en/register', async () => {
    await buyer.getByLabel('Your name').fill('Main Journey (DEMO)');
    await buyer.locator('input[name=email]').fill(email);
    await buyer.locator('input[name=password]').fill(PASSWORD);
    await press(button(main(buyer), 'Create account'));
  });
  await buyer.waitForURL((url) => url.pathname === '/en/account');
  await go(buyer, '/en/account?show=menu', button(main(buyer), 'Sign out'), 'the account');
  await handy(buyer, 'account');
  await press(button(main(buyer), 'Sign out'));
  await buyer.waitForURL((url) => url.pathname === '/en');
  await go(buyer, '/en/sign-in?next=/en/cart', button(main(buyer), 'Continue with email'), 'signing in');
  await handy(buyer, 'sign-in');
  await buyer.locator('input[autocomplete=current-password]').fill(PASSWORD);
  await buyer.locator('form:has(input[autocomplete=current-password]) input[name=email]').fill(email);
  await follow(buyer, button(main(buyer), 'Continue with email'), main(buyer).getByRole('heading', { level: 1, name: 'Your cart' }), 'signed in, the cart');
  await buyer.waitForURL((url) => url.pathname === '/en/cart');
  console.log('1 an account with an email address: made, signed out, signed in again');

  // 2. Looks for a phone and orders it.
  await findsAPhone(buyer, false);
  await follow(buyer, main(buyer).getByRole('link', { name: 'Continue to checkout' }), buyer.locator('input[name=landmark]'), 'the checkout');
  await address(buyer, { phone: `0916${digits(6)}`, guest: false });
  await handy(buyer, 'checkout-address');
  await press(button(main(buyer), 'Save address'));
  const review = button(main(buyer), 'Review');
  await review.waitFor();
  await press(review);
  await places(buyer).waitFor();
  await handy(buyer, 'checkout-review');
  const title = main(buyer).getByRole('heading', { level: 1, name: new RegExp(String.raw`${SHORT}-[A-Z0-9]{6}`) });
  await follow(buyer, places(buyer), title, 'placing the order');
  await buyer.waitForURL(/\/en\/orders\/[0-9a-f-]{36}$/);
  const code = (await title.innerText()).match(new RegExp(String.raw`${SHORT}-[A-Z0-9]{6}`))[0];
  await handy(buyer, 'order');
  console.log(`2 a phone found by its name, and ordered: ${code}`);

  // 3. A guest.
  const guest = await open('the guest');
  await findsAPhone(guest, true);
  await follow(guest, main(guest).getByRole('link', { name: 'Continue to checkout' }), main(guest).getByRole('link', { name: 'Order as a guest' }), 'signing in, for a guest');
  await handy(guest, 'guest-sign-in');
  await follow(guest, main(guest).getByRole('link', { name: 'Order as a guest' }), guest.locator('input[name=landmark]'), 'the guest\'s checkout');
  await address(guest, { phone: `0911${digits(6)}`, guest: true });
  // What is brought stands chosen, and since D-182 a guest may also collect it.
  await main(guest).getByLabel(/Collect at the shop/).waitFor();
  expect(!(await main(guest).getByLabel(/Collect at the shop/).isChecked()), 'collection is chosen although the shop brings it');
  await handy(guest, 'guest-checkout');
  await press(button(main(guest), 'Review'));
  await places(guest).waitFor();
  await follow(guest, places(guest), main(guest).getByText('Keep your order. Without its link you cannot follow it'), 'placing the guest\'s order');
  await handy(guest, 'guest-placed');
  await follow(guest, main(guest).getByRole('link', { name: 'Open your order page' }), main(guest).getByText('You ordered as a guest.'), 'the guest\'s order');
  await handy(guest, 'guest-order');
  console.log('3 a guest finds and orders one without an account');

  // 4. The shop answers the member's order.
  const store = (await caller(buyer)('GET', '/api/v1/me/orders')).body[0].seller_orders[0];
  const phone = SHOPS[store.store_slug];
  const shop = await open('the shop');
  await go(shop, '/en/sign-in?next=/en/seller', shop.locator('input[type=tel]'), 'signing in, for a shop', { first: true });
  await beforeItAnswers(shop, '/en/sign-in?next=/en/seller', async () => {
    await shop.locator('input[type=tel]').fill(phone);
    await press(button(main(shop), 'Send code'));
  });
  await shop.getByText('We sent a code').waitFor();
  await shop.locator('input[name=code]').fill(await texted(caller(shop), phone));
  await press(button(main(shop), 'Sign in'));
  await shop.waitForURL(/\/en\/seller\/[0-9a-f-]{36}/);
  const orders = `${new URL(shop.url()).pathname.match(/^\/en\/seller\/[0-9a-f-]{36}/)[0]}/orders`;
  await go(shop, orders, main(shop).getByRole('link', { name: new RegExp(`^Order ${code}`) }), 'the shop\'s orders');
  await handy(shop, 'shop-orders');
  await follow(shop, main(shop).getByRole('link', { name: new RegExp(`^Order ${code}`) }), button(main(shop), 'Accept the order'), 'the shop\'s order');
  await handy(shop, 'shop-order');
  await press(button(main(shop), 'Accept the order'));
  await press(button(main(shop), 'Mark as packed'));
  await press(button(main(shop), 'Send with a rider'));
  await shop.locator('input[name=name]').fill('Demo Rider');
  await press(shop.locator('form button[type=submit]'));
  await shop.getByText('On the way').first().waitFor();
  const shownCode = buyer.locator('[data-handover-code] .price');
  await again(buyer, shownCode, 'the order on its way');
  const handover = (await shownCode.innerText()).trim();
  await handy(buyer, 'order-on-the-way');
  await press(button(main(shop), 'Enter the buyer\'s code'));
  await shop.locator('input[name=code]').fill(handover);
  await press(shop.locator('form button[type=submit]'));
  await shop.getByText('Delivered').first().waitFor();
  await again(buyer, button(main(buyer), 'The goods are right'), 'the order that arrived');
  await press(button(main(buyer), 'The goods are right'));
  await main(buyer).getByText('Completed').first().waitFor();
  console.log('4 the shop accepted, packed and sent it, and typed the buyer\'s code; the buyer has the phone');

  // 5. Telegram.
  const person = await open('the person with Telegram', { program: false });
  // The page asks whether a sign-in is waiting in this browser. On a slow network
  // that answer ("none") can come after the next one, and must not undo it.
  let begun;
  const begins = new Promise((resolve) => { begun = resolve; });
  let held = 0;
  await person.route('**/auth/telegram/sign-in/check', async (route) => {
    const answer = await route.fetch();
    if (held++ === 0) await begins;
    await route.fulfill({ response: answer }).catch(() => {});
  });
  await go(person, '/en/sign-in?next=/en/cart', person.getByRole('button', { name: 'Continue with Telegram' }), 'signing in, with Telegram', { first: true });
  const answered = person.waitForResponse((response) => response.url().endsWith('/auth/telegram/sign-in'));
  await press(person.getByRole('button', { name: 'Continue with Telegram' }));
  await (await answered).finished();
  await person.locator('section[data-telegram-sign-in=waiting] a').waitFor();
  expect(held > 0, 'no answer was held back');
  begun();
  await person.waitForTimeout(1_500);
  const link = person.locator('section[data-telegram-sign-in=waiting] a');
  await link.waitFor();
  await handy(person, 'telegram-waiting');
  const start = new RegExp(`^https://t\\.me/${BOT}\\?start=(si-[A-Za-z0-9_-]{43})$`).exec(await link.getAttribute('href'));
  expect(start, 'the link does not open the bot');
  const telegramId = 800_000_000 + randomInt(100_000_000);
  await telegramSends(telegramId, { text: `/start ${start[1]}` });
  const shown = await telegramSends(telegramId, { contact: { phone_number: `2519${digits(8)}`, first_name: 'Journey', user_id: telegramId } });
  await person.unroute('**/auth/telegram/sign-in/check');
  await signInBox(person).waitFor();
  await handy(person, 'telegram-code');
  await typeCode(signInBox(person), codeOf(shown));
  await press(person.locator('section[data-telegram-sign-in=choosing]').getByRole('button', { name: 'Create a new account' }));
  await person.waitForURL((url) => url.pathname === '/en/cart');
  console.log('5 signed in with Telegram: the number, the code, a new account');

  // 6. A digital item. What is for sale is made by the API; the rest on the pages.
  const seller = shop;
  const asShop = caller(seller);
  const sellerId = orders.split('/')[3];
  const done = async (answer, what) => {
    const { status, body } = await answer;
    expect(status >= 200 && status < 300, `${what}: ${status} ${JSON.stringify(body)}`);
    return body;
  };
  await done(asShop('PUT', `/api/v1/seller/${sellerId}/buyer-payment-account`, { kind: 'telebirr', account_name: 'Demo Shop (DEMO)', account_number: '0911 000 998' }), 'where buyers pay');
  const listing = await seller.evaluate(async ([id, run, cover]) => {
    const csrf = decodeURIComponent((document.cookie.split('; ').find((c) => c.startsWith('markx_csrf=')) || '=').split('=')[1]);
    const categories = await (await fetch('/api/v1/catalog/categories?lang=en')).json();
    const all = (list) => list.flatMap((one) => [one, ...all(one.children ?? [])]);
    const form = new FormData();
    form.append('listing', JSON.stringify({
      category_id: all(categories).at(-1).id, title_en: `Course code ${run} (DEMO)`, description_en: 'A made-up licence key for the demo.', condition: 'new', handmade: false,
      price_santim: 15000, quantity: 0, digital_delivery: 'key', delivers_by_seller_rider: false, offers_shop_collection: false, accepts_banned_list: true,
    }));
    form.append('photos', new Blob([Uint8Array.from(atob(cover), (c) => c.charCodeAt(0))], { type: 'image/png' }), 'cover.png');
    const answer = await fetch(`/api/v1/seller/${id}/listings?lang=en`, { method: 'POST', body: form, headers: { 'X-MarkX-Client': 'web', 'X-CSRF-Token': csrf } });
    return { status: answer.status, body: await answer.json() };
  }, [sellerId, RUN, COVER]);
  expect(listing.status === 201, `the listing: ${listing.status} ${JSON.stringify(listing.body)}`);
  const worker = spawnSync('uv', ['run', 'python', '-m', 'markx.worker', '--once'], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(worker.status === 0, `the worker pass failed: ${worker.stderr.slice(-400)}`);
  await go(person, `/en/p/${listing.body.slug}`, button(main(person), 'Add to cart').first(), 'the digital item');
  await handy(person, 'digital-product');
  await press(button(main(person), 'Add to cart').first());
  await main(person).getByText('Added to your cart').waitFor();
  await go(person, '/en/cart', main(person).getByRole('link', { name: 'Continue to checkout' }), 'the cart with it');
  await handy(person, 'digital-cart');
  await follow(person, main(person).getByRole('link', { name: 'Continue to checkout' }), button(main(person), 'Review'), 'its checkout');
  await handy(person, 'digital-checkout');
  await press(button(main(person), 'Review'));
  await places(person).waitFor();
  await follow(person, places(person), main(person).getByRole('heading', { level: 1, name: new RegExp(String.raw`${SHORT}-[A-Z0-9]{6}`) }), 'placing the digital order');
  await handy(person, 'digital-order');
  const digital = (await main(person).getByRole('heading', { level: 1 }).innerText()).match(new RegExp(String.raw`${SHORT}-[A-Z0-9]{6}`))[0];
  await go(seller, orders, main(seller).getByRole('link', { name: new RegExp(`^Order ${digital}`) }), 'the shop\'s orders again');
  await follow(seller, main(seller).getByRole('link', { name: new RegExp(`^Order ${digital}`) }), button(main(seller), 'Accept the order'), 'the digital order, for the shop');
  await press(button(main(seller), 'Accept the order'));
  await seller.getByText('Confirmed by the shop').first().waitFor();
  const pay = main(person).locator('[data-digital-pay]');
  await again(person, pay, 'where to pay');
  await pay.getByText('+251 911 000 998', { exact: false }).or(pay.getByText('0911000998', { exact: false })).or(pay.getByText('0911 000 998', { exact: false })).first().waitFor();
  await handy(person, 'digital-pay');
  await press(button(pay, 'I have paid'));
  await pay.getByLabel('The payment’s reference number', { exact: false }).fill(`DEMO${RUN}`);
  await handy(person, 'digital-paid-form');
  await press(button(pay, 'Tell the shop'));
  await pay.getByText(`reference DEMO${RUN}.`, { exact: false }).waitFor();
  await again(seller, main(seller).locator('[data-buyer-said-paid]'), 'what the buyer says');
  await main(seller).locator('[data-buyer-said-paid]').getByText(`reference DEMO${RUN}`, { exact: false }).waitFor();
  await handy(seller, 'digital-shop');
  await press(button(main(seller), 'Record the payment and release the item'));
  const release = main(seller).locator('form', { has: seller.locator('select[name=method]') });
  await release.getByLabel('Licence key for', { exact: false }).fill(KEY);
  await handy(seller, 'digital-release');
  await press(button(release, 'Record the payment and release the item'));
  await main(seller).getByText('Released to the buyer.').waitFor();
  await again(person, main(person).getByText(KEY), 'the key');
  await handy(person, 'digital-key');
  console.log('6 a digital item: where to pay, "I have paid", the payment recorded, and the key is there');

  nothingElseWentWrong([]);
  if (SLOW) console.log(`the slowest pages: ${slowest.sort((a, b) => b[0] - a[0]).slice(0, 8).map(([ms, label]) => `${label} ${(ms / 1000).toFixed(1)} s`).join('; ')}`);
  console.log(`THE MAIN JOURNEYS (${SLOW ? 'a small, slow phone' : ENGINE}): ALL PASSED`);
} catch (error) {
  // What stood on every open page when it stopped.
  if (shots) for (const [index, page] of browser.contexts().flatMap((context) => context.pages()).entries()) await page.screenshot({ path: `${shots}/stopped-${SLOW ? 'small' : ENGINE}-${index}.png`, fullPage: true }).catch(() => {});
  throw error;
} finally {
  await browser.close();
}
