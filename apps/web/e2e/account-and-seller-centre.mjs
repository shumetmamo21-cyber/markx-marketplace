// The account, buying and the seller centre in their new form (D-124): one
// purchase from the empty account to the shop's sales of the month, in a real
// browser on 360-pixel phones with a touch screen, against a running API
// (8000) and web app (3000) filled by scripts/seed_demo.py (DEMO data):
//
//   node e2e/account-and-seller-centre.mjs [screenshot-folder]
//
// 1. A visitor who taps the account signs in and comes to its menu: who they
//    are, their orders, and a short list of places, each with what stands
//    there now; no form and no list of settings. Every place opens alone and
//    leads back. Somebody new reads "none yet" and a way on, never a blank.
// 2. A name, an address and the language are changed in their own places,
//    and the menu says so; the address is removed again. What was done is read
//    out to someone who cannot see it.
// 3. The cart holds two versions of one phone: each line opens its own
//    version, and the total and the way on stay at the bottom of the screen;
//    whoever changes a number with the keyboard stays there.
// 4. The first address is typed at checkout, and the shop's rider brings the
//    goods from then on; a second one is saved by "Review" itself. Checkout
//    says its four steps and which one it is, what the order comes to so far,
//    and takes the reader to the review, which names the address, the way, the
//    payment and the phones; the total is that of the cart and the delivery.
//    A price that comes too late, after another choice, shows nothing, and a
//    total that has changed meanwhile is called new. After the order its page
//    says that it is placed, and the cart has no number.
// 5. The buyer's account counts what is to receive; the order says where it
//    is, step by step. The other language in the menu opens the same list.
// 6. The shop's owner reads first what waits: new orders and until when, the
//    orders to prepare, this month's sales, fees and bills, as the API counts
//    them, then what a shop does most. Each number leads to its list, and
//    follows the order through the shop: answered, packed, sent, handed over.
//    What is to be done stands on the first screen, above the bottom bar, and
//    a second tap on "Accept the order" does not pack it: the button that
//    comes to stand there takes no tap at first.
// 7. The buyer has the goods: nothing is to receive any more, the phones are
//    to review, and the shop's sales of the month have grown by their price,
//    on the page of its figures too. A review is thanked for.
// 8. A price that changed while it lay in the cart, one that rises while
//    checkout is open, then a phone that is sold out at the last step: checkout
//    says so at once and leads to the cart, where it is put right. A rider the
//    shop does not send any more is named, with what is chosen now. An order
//    whose answer was lost: whatever is changed afterwards leads to it, and
//    there is no second one.
// 9. The team, an offer and a listing's photos: of two quick taps the second
//    does nothing; someone taken off the team is put back with one tap, a new
//    offer is named above the list, and a photo goes only after a question.
// 10. Checkout as a guest with something in the cart, up to the button; a
//    number too short to be one is named as the reason.
// 11. The same pages without any script, at 320 pixels, there also with names
//    longer than a line, with letters twice as large, on a tablet and on a
//    wide screen, where the summary stands beside the cart and the shop's
//    screens beside the page, on a phone held sideways, and in the light mode,
//    which shows no photo.
// 12. Each of them within the limits of e2e/page-weight.mjs.
// 13. An order the shop declines: the buyer is told so, and the shop is not
//    told of money that will not come. The listing is ended, after a question.
// 14. A buyer's problem with the goods stands above everything else, in the
//    seller centre and on the order, with the shop's answer under it, until
//    the shop has answered, and again once the buyer has written more.
//
// The pages are checked by axe in English and in Amharic. Each run makes one
// new account, an order of two phones, which it completes, two of a single
// phone (one the shop declines, one with a problem, which stays open for
// MarkX's staff), an offer and a listing, which it takes down again.
import { randomInt } from 'node:crypto';
import { mkdirSync } from 'node:fs';
import { createRequire } from 'node:module';
import { join } from 'node:path';

import { checkAccessibility } from './a11y.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const BASE = process.env.MARKX_WEB_ORIGIN || 'http://localhost:3000';
const shots = process.argv[2];
if (shots) mkdirSync(shots, { recursive: true });
const SHOPS = { 'merkato-mobile': '0911000901', 'bole-phone-house': '0911000902', 'piassa-electronics': '0911000903' };
const BUYER = `0922${randomInt(100000, 1000000)}`;
const NAME = 'Selam Demo';
const PHONE = { viewport: { width: 360, height: 800 }, hasTouch: true, isMobile: true };

function expect(condition, message) {
  if (!condition) throw new Error(message);
}

function caller(page) {
  return (method, path, body) => page.evaluate(async ([m, p, b]) => {
    const csrf = decodeURIComponent((document.cookie.split('; ').find((c) => c.startsWith('markx_csrf=')) || '=').split('=')[1]);
    const r = await fetch(p, { method: m, cache: 'no-store', headers: { 'Content-Type': 'application/json', 'X-MarkX-Client': 'web', 'X-CSRF-Token': csrf }, body: b ? JSON.stringify(b) : undefined });
    return { status: r.status, body: await r.json().catch(() => null) };
  }, [method, path, body]);
}

const texted = async (call, phone) => (await call('GET', `/api/v1/dev/sms-inbox?phone=${phone}`)).body.at(-1).text.match(/\b\d{6}\b/)[0];

/** On the sign-in page, as a person does it: the number, the code, the button. */
async function signIn(page, phone) {
  await page.fill('input[type=tel]', phone);
  await page.getByRole('button', { name: 'Send code' }).tap();
  await page.getByText('We sent a code').waitFor();
  await page.fill('input[name=code]', await texted(caller(page), phone));
  await page.getByRole('button', { name: 'Sign in', exact: true }).tap();
}

const errors = [];
let cutOff = false; // the journey itself has taken the connection away
const watch = (page, who) => {
  page.on('console', (m) => {
    if (cutOff && /ERR_CONNECTION_FAILED/.test(m.text())) return;
    if (m.type() === 'error' && !/_rsc=|404 \(Not Found\)/.test(m.text())) errors.push(`${who}: ${m.text().slice(0, 160)}`);
  });
  page.on('pageerror', (error) => errors.push(`${who}: ${String(error).slice(0, 160)}`));
};

async function shot(page, name) {
  if (shots) await page.screenshot({ path: join(shots, `account-${name}.png`) });
}

// By the width the page has to stand in: `window.innerWidth` grows with a page
// that is too wide for a phone, so that nothing would ever be.
async function fits(page, label) {
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(wide <= 0, `${label}: ${wide}px wider than the screen`);
}

/** Every one of the `names` that people have typed, written as one word longer
 * than a phone is wide: the page gets no wider. Written and measured at once,
 * before its own script can put them back. Says how many stood there. */
async function fitsLongNames(page, label, names) {
  const { written, wide } = await page.evaluate((known) => {
    let count = 0;
    const texts = document.createTreeWalker(document.querySelector('main'), NodeFilter.SHOW_TEXT);
    for (let node = texts.nextNode(); node; node = texts.nextNode()) {
      const long = known.reduce((words, name) => words.replaceAll(name, 'Longword'.repeat(9)), node.textContent);
      if (long === node.textContent || node.parentElement.closest('script')) continue;
      node.textContent = long;
      count += 1;
    }
    return { written: count, wide: document.documentElement.scrollWidth - document.documentElement.clientWidth };
  }, names);
  expect(wide <= 0, `${label}: ${wide}px wider than the screen with a name longer than that`);
  return written;
}

/** Large letters may break a long word once; in three lines or more its
 * column is squeezed to a few letters. */
async function unsqueezed(page, label) {
  const squeezed = await page.evaluate(() => [...document.querySelectorAll('main *')].filter((el) => !el.closest('.sr-only, svg, select, textarea') && el.checkVisibility()).flatMap((el) => [...el.childNodes]).filter((node) => node.nodeType === Node.TEXT_NODE)
    .flatMap((node) => [...node.textContent.matchAll(/[^\s-]{2,20}/g)].filter((word) => {
      const range = document.createRange();
      range.setStart(node, word.index);
      range.setEnd(node, word.index + word[0].length);
      return new Set([...range.getClientRects()].filter(({ width }) => width > 0).map(({ top }) => Math.round(top))).size > 2;
    }).map(([word]) => word)));
  expect(squeezed.length === 0, `${label}: squeezed to a few letters in a line: ${squeezed.slice(0, 6).join(', ')}`);
}

/** Two quick taps of a finger at one place, by someone who is not sure of the
 * first. The page is not scrolled for them: what is tapped must be in sight. */
async function tapTwice(page, button) {
  await button.tap({ trial: true }); // in view, and no action is still settling
  const { x, y, width, height } = await button.boundingBox();
  const at = [x + width / 2, y + height / 2];
  await page.touchscreen.tap(...at);
  await page.waitForTimeout(250);
  await page.touchscreen.tap(...at);
}

/** That something stands on the first screen, above the bar at its bottom. */
async function inSight(page, part, label) {
  await part.waitFor();
  const { y, height } = await part.boundingBox();
  const { y: end } = await page.locator('.bottom-bar').boundingBox();
  expect(y >= 0 && y + height <= end, `${label} is not on the first screen: it ends at ${Math.round(y + height)} px, the bar begins at ${Math.round(end)}`);
}

/** That what has just been said has the place of the keyboard, so that a
 * screen reader reads it: that line itself, not the whole page around it. */
const readOut = (page, words, label) => until(page, (said) => {
  const at = document.activeElement;
  return at?.getAttribute('role') === 'status' && at.textContent.includes(said);
}, words, `${label}: nobody who listens is told "${words}"`);

/** How many milliseconds pass on a page from one moment to another; each is a
 * function that says whether it has come. */
const between = (page, from, to) => page.evaluate(`(async () => {
  const moment = async (come) => {
    for (const end = performance.now() + 15_000; !come(); await new Promise((go) => setTimeout(go, 20))) if (performance.now() > end) return NaN;
    return performance.now();
  };
  const began = await moment(${from});
  return Math.round(await moment(${to}) - began);
})()`);

/** What a page sends to a phone that has never been here, before pictures, in
 * KB: counted as in e2e/page-weight.mjs. */
async function weigh(state, path) {
  const context = await browser.newContext({ viewport: PHONE.viewport, deviceScaleFactor: 1, storageState: state });
  const page = await context.newPage();
  const cdp = await context.newCDPSession(page);
  await cdp.send('Network.enable');
  await cdp.send('Network.setCacheDisabled', { cacheDisabled: true });
  const kinds = new Map();
  const sent = { path, all: 0, script: 0 };
  cdp.on('Network.responseReceived', ({ requestId, type }) => kinds.set(requestId, type));
  cdp.on('Network.loadingFinished', ({ requestId, encodedDataLength }) => {
    const kind = kinds.get(requestId);
    if (kind === 'Image') return;
    sent.all += encodedDataLength / 1024;
    if (kind === 'Script') sent.script += encodedDataLength / 1024;
  });
  await page.goto(`${BASE}${path}`, { waitUntil: 'networkidle' });
  await context.close();
  return sent;
}

const birr = (santim) => `ETB ${(santim / 100).toLocaleString('en', { minimumFractionDigits: santim % 100 ? 2 : 0 })}`;
const until = async (page, ready, arg, message) => page.waitForFunction(ready, arg, { timeout: 10_000 }).catch(() => { throw new Error(message); });
const cartSays = (page, items, when) => until(page, (wanted) => (document.querySelector('header [data-cart-count]')?.textContent ?? null) === wanted, items, `${when}: the cart does not say ${items ?? 'nothing'}`);
const main = (page) => page.getByRole('main');
const heading = (page, words, level = 1) => main(page).getByRole('heading', { name: words, exact: true, level }).waitFor();
const place = (page, name) => main(page).getByRole('navigation', { name: 'The parts of your account' }).getByRole('link', { name: new RegExp(`^${name}`) });
/** One of the three ways into the orders: its number, or none. */
const tile = async (page, words) => (await main(page).getByRole('link', { name: new RegExp(`${words}$`) }).innerText()).replace(words, '').trim() || null;
/** The steps on a page as they stand: [name, state]. */
const steps = (page, label) => main(page).getByRole('list', { name: label }).locator('> li').evaluateAll((items) => items.map((item) => [
  item.lastElementChild.firstChild.textContent.trim(),
  item.getAttribute('aria-current') === 'step' ? 'now' : item.querySelector('.sr-only') ? 'done' : 'next',
]));
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const menu = `${BASE}/en/account?show=menu`;

const browser = await chromium.launch();
try {
  // 1. The menu of the account, for somebody new.
  const context = await browser.newContext(PHONE);
  const page = await context.newPage();
  watch(page, 'buyer');
  await page.goto(`${BASE}/en`);
  await page.getByRole('banner').getByRole('link', { name: 'Sign in' }).tap();
  await page.waitForURL(/\/en\/sign-in\?next=/);
  await signIn(page, BUYER);
  await page.waitForURL(menu);
  await heading(page, 'Your account');
  const call = caller(page);
  expect((await main(page).locator('form, input, select, textarea').count()) === 0, 'the menu of the account holds a form');
  for (const words of ['To receive', 'To review', 'All orders']) expect((await tile(page, words)) === null, `${words} has a number for somebody new`);
  const rows = await main(page).getByRole('navigation', { name: 'The parts of your account' }).getByRole('link').evaluateAll((links) => links.map((link) => ({ words: link.innerText.replace(/\s+/g, ' ').trim(), height: link.getBoundingClientRect().height })));
  const wanted = ['Addresses None saved yet', 'Sign-in and security Email, password, Telegram', 'Notifications Nothing new', 'Language English', 'Become a seller Open your own shop on MarkX', 'Help and support Answers, contact, your data'];
  expect(same(rows.map((row) => row.words), wanted), `the places of the account: ${JSON.stringify(rows.map((row) => row.words))}`);
  expect(rows.every((row) => row.height >= 48), `a place is lower than 48 px: ${rows.map((row) => row.height)}`);
  await main(page).getByRole('button', { name: 'Sign out', exact: true }).waitFor();
  await fits(page, 'the menu');
  await shot(page, 'menu-new');
  for (const [name, title] of [['Addresses', 'Addresses'], ['Sign-in and security', 'Sign-in and security'], ['Notifications', 'Notifications'], ['Language', 'Language'], ['Help and support', 'Help and support']]) {
    await place(page, name).tap();
    await heading(page, title);
    expect((await main(page).getByRole('heading', { level: 1 }).count()) === 1, `${name}: more than one part`);
    await until(page, (own) => document.title.startsWith(own), title, `${name}: the browser's tab does not say so`);
    await fits(page, name);
    await checkAccessibility(page, `${name} (en)`);
    await main(page).getByRole('link', { name: 'Your account', exact: true }).tap();
    await page.waitForURL(menu);
    await heading(page, 'Your account');
  }
  await main(page).getByRole('link', { name: /To receive$/ }).tap();
  await main(page).getByText('Nothing is on its way to you right now.').waitFor();
  await main(page).getByRole('link', { name: 'To review' }).tap();
  await main(page).getByText('Nothing to rate right now.').waitFor();
  await main(page).getByRole('link', { name: 'All orders' }).tap();
  await main(page).getByText('You have no orders yet.').waitFor();
  expect((await main(page).getByRole('link', { name: 'Find products' }).getAttribute('href')) === '/en', 'no way on from the empty orders');
  await shot(page, 'orders-none');
  console.log(`1 a new account: a menu of ${rows.length} places and the orders, each place alone and back; nothing there yet, said in words`);

  // 2. A name, an address, the language.
  await page.goto(menu);
  await main(page).getByRole('link', { name: 'Edit your name' }).tap();
  await page.getByLabel('Your name (shops see it on your orders)').fill(NAME);
  await page.getByRole('button', { name: 'Save' }).tap();
  await readOut(page, 'Saved.', 'after a new name');
  await page.goto(`${BASE}/en/account?show=addresses`);
  const { body: zones } = await call('GET', '/api/v1/delivery/zones');
  const zone = zones.find((z) => z.code === 'bole');
  const area = zone.areas.find((a) => a.is_active).id;
  const form = page.locator('section[aria-labelledby=addresses] form');
  await form.locator('input[name=recipient]').fill(NAME);
  await form.locator('input[name=phone]').fill('0911');
  await form.locator('select[name=area]').selectOption(area);
  await form.locator('input[name=landmark]').fill('Beside the demo bakery');
  await form.getByRole('button').tap();
  await main(page).getByRole('alert').filter({ hasText: 'Enter an Ethiopian mobile number.' }).waitFor();
  await until(page, () => document.activeElement?.name === 'phone', null, 'the buyer is not taken back to the number');
  await form.locator('input[name=phone]').fill(BUYER);
  await form.getByRole('button').tap();
  await main(page).locator('li', { hasText: 'Beside the demo bakery' }).waitFor();
  await readOut(page, 'Address saved.', 'after a new address');
  expect((await form.locator('input[name=recipient], input[name=landmark]').evaluateAll((fields) => fields.map((field) => field.value).join(''))) === '', 'the saved address still stands in the form, ready to be saved twice');
  await page.goto(menu);
  expect((await main(page).innerText()).includes(NAME), 'the menu does not greet by the name');
  expect((await place(page, 'Addresses').innerText()).includes('1 saved'), 'the menu does not count the address');
  await place(page, 'Addresses').tap();
  await main(page).getByRole('button', { name: 'Remove this address' }).tap();
  await main(page).locator('li', { hasText: 'Beside the demo bakery' }).waitFor({ state: 'detached' });
  await readOut(page, 'Address removed.', 'after an address was removed');
  await page.goto(menu);
  expect((await place(page, 'Addresses').innerText()).includes('None saved yet'), 'the menu still counts the address that was removed');
  await place(page, 'Language').tap();
  await main(page).getByRole('link', { name: 'አማርኛ' }).tap();
  await page.waitForURL(`${BASE}/am/account?show=language`);
  await checkAccessibility(page, 'the language (am)');
  // The language chosen last is remembered: MarkX's plain address opens in it
  // (without a choice it opens in Amharic).
  await main(page).getByRole('link', { name: 'English' }).tap();
  await page.waitForURL(`${BASE}/en/account?show=language`);
  await page.goto(BASE);
  expect(new URL(page.url()).pathname === '/en', `MarkX forgot the language: its address opens ${page.url()}`);
  await page.goto(menu);
  console.log('2 the name, an address and the language, each in its own place; the menu says them, and the language is remembered');

  // 3. The cart: two versions of one phone from one shop.
  const pair = await (async () => {
    for (const { slug } of (await call('GET', '/api/v1/search?q=&lang=en&limit=50')).body.results) {
      const { offers } = (await call('GET', `/api/v1/catalog/products/${slug}/offers`)).body;
      for (const store of Object.keys(SHOPS)) {
        const own = offers.filter((offer) => offer.store_slug === store && offer.in_stock && !offer.digital_delivery && offer.made_to_order_days === null && offer.delivers_by_seller_rider);
        const second = own.find((offer) => offer.variant_id !== own[0].variant_id);
        if (second && own[0].price_santim + second.price_santim < 4_500_000) return { slug, store, offers: [own[0], second] };
      }
    }
    throw new Error('no demo shop sells two versions of one product');
  })();
  for (const offer of pair.offers) expect((await call('PUT', `/api/v1/cart/items/${offer.id}`, { quantity: 1 })).status === 200, 'the cart refused a phone');
  await page.goto(`${BASE}/en/cart`);
  const lines = main(page).locator('section li');
  await lines.nth(1).waitFor();
  await cartSays(page, '2', 'with two phones');
  const goods = pair.offers[0].price_santim + pair.offers[1].price_santim;
  const bar = page.locator('.buy-bar');
  expect((await bar.innerText()).includes(birr(goods)), `the cart's total is not ${birr(goods)}: ${await bar.innerText()}`);
  const box = await bar.boundingBox();
  expect(Math.round(box.y + box.height) === 800, `the total and the way on do not stay at the bottom of the screen: ${JSON.stringify(box)}`);
  await fits(page, 'the cart');
  await shot(page, 'cart');
  await checkAccessibility(page, 'the cart with two phones (en)');
  expect((await main(page).getByText(/ each$/).count()) === 0, 'the price of one stands beside a single phone');
  expect((await main(page).getByText('Delivery is added at checkout, for your area.').filter({ visible: true }).count()) === 1, 'the cart does not say when the delivery comes');
  const versions = (await call('GET', '/api/v1/cart?lang=en')).body.groups[0].items;
  for (const offer of pair.offers) {
    const version = versions.find((item) => item.offer_id === offer.id).variant_label;
    await page.goto(`${BASE}/en/cart`);
    await main(page).locator(`section li a[href*="variant=${offer.variant_id}"]`).tap();
    await page.waitForURL(new RegExp(`/en/p/${pair.slug}\\?variant=${offer.variant_id}`));
    await until(page, (price) => document.querySelector('.buy-bar')?.textContent.includes(price) || document.querySelector('main')?.textContent.includes(price), birr(offer.price_santim), 'the version in the cart is not the one its line opens');
    expect((await main(page).locator('section[aria-labelledby=variant] [aria-current=true]').innerText()).trim() === version, `the line opens another version than ${version}`);
  }
  await page.goto(`${BASE}/en/cart`);
  await main(page).locator('select').first().focus();
  await main(page).locator('select').first().selectOption('2');
  await cartSays(page, '3', 'with one phone more');
  await until(page, () => document.activeElement === document.querySelector('main select'), null, 'after a new number the keyboard has lost its place');
  const [{ price_santim: one }] = versions;
  const two = await lines.first().innerText();
  expect(two.includes(birr(2 * one)) && two.includes(`${birr(one)} each`), `two of a phone for ${birr(one)}: ${two}`);
  expect((await bar.innerText()).includes('(3)') && (await bar.innerText()).includes(birr(goods + one)), `three phones for ${birr(goods + one)}: ${await bar.innerText()}`);
  await main(page).locator('select').first().selectOption('1');
  await cartSays(page, '2', 'with one phone less');
  console.log(`3 the cart: two versions of ${pair.slug}, each line opens its own; ${birr(goods)} and the way on at the bottom of the screen`);

  // 4. Checkout. The first address is typed here: whoever has just said where
  // they live is not left to collect the goods.
  await main(page).getByRole('link', { name: 'Continue to checkout' }).tap();
  await page.waitForURL(`${BASE}/en/checkout`);
  const soFar = page.locator('[data-so-far]');
  await soFar.getByText('Add your address to see how each shop delivers and what it costs.').waitFor();
  expect((await steps(page, 'The steps of checkout'))[0][1] === 'now', 'without an address checkout does not begin with it');
  const newAddress = main(page).locator('form');
  const typeAddress = async (landmark, where = area) => {
    await newAddress.locator('input[name=recipient]').fill(NAME);
    await newAddress.locator('input[name=phone]').fill(BUYER);
    await newAddress.locator('select[name=area]').selectOption(where);
    await newAddress.locator('input[name=landmark]').fill(landmark);
  };
  await typeAddress('Beside the demo bakery');
  await newAddress.getByRole('button', { name: 'Save address' }).tap();
  await readOut(page, 'Address saved.', 'after the first address');
  const rider = main(page).getByLabel(/The shop's rider/);
  await rider.waitFor();
  expect(await rider.isChecked(), 'after the first address the goods are still to be collected');
  await soFar.getByText('Total', { exact: true }).first().waitFor();
  const at = await steps(page, 'The steps of checkout');
  expect(same(at.map(([name]) => name), ['Address', 'Delivery', 'Payment', 'Review']) && at[0][1] === 'done' && at[1][1] === 'now' && at[3][1] === 'next', `the steps of checkout: ${JSON.stringify(at)}`);
  // A second one, in another sub-city: "Review" does not pass over what was
  // typed.
  const addresses = main(page).locator('input[name=address]');
  const another = main(page).getByRole('button', { name: 'Add a new address' });
  await another.tap();
  await main(page).getByRole('button', { name: 'Use a saved address' }).tap();
  await until(page, () => document.activeElement?.textContent === 'Add a new address', null, 'after "Use a saved address" the keyboard is not back on the button');
  await another.tap();
  await until(page, () => document.activeElement?.name === 'recipient', null, 'the form for another address does not begin at its first answer');
  await typeAddress('Behind the demo school', zones.find((one) => one.code === 'piassa').areas.find((a) => a.is_active).id);
  await soFar.getByRole('button', { name: 'Review' }).tap();
  await readOut(page, 'Address saved.', 'after "Review" with another address typed');
  expect((await addresses.count()) === 2 && (await addresses.nth(1).isChecked()), '"Review" has passed over the address that was typed');
  await addresses.first().check();
  const fee = Number((await main(page).locator('label', { hasText: "The shop's rider" }).locator('.price').innerText()).replace(/[^\d.]/g, '')) * 100;
  await until(page, (total) => document.querySelector('.buy-bar').textContent.includes(total), birr(goods + fee), `the order so far does not come to ${birr(goods + fee)}`);
  const stands = await bar.boundingBox();
  expect(Math.round(stands.y + stands.height) === 800, `what the order comes to does not stay at the bottom of the screen: ${JSON.stringify(stands)}`);
  await checkAccessibility(page, 'checkout, before the review (en)');
  await shot(page, 'checkout');
  await soFar.getByRole('button', { name: 'Review' }).tap();
  const review = main(page).getByRole('heading', { name: '4. Review and place the order' });
  await review.waitFor();
  expect(await review.evaluate((el) => el === document.activeElement && el.getBoundingClientRect().top >= 0 && el.getBoundingClientRect().top < window.innerHeight), 'the reader is not taken to the review');
  expect((await steps(page, 'The steps of checkout')).every(([, state], index) => state === (index === 3 ? 'now' : 'done')), 'the review is not the step it says');
  const { name_en: where } = zone.areas.find((one) => one.id === area);
  const reviewed = (await main(page).locator('section[aria-labelledby=step4]').innerText()).replace(/\s+/g, ' ');
  for (const words of [`Address: ${NAME} · ${where} · Beside the demo bakery`, 'Payment: Cash at the door', "Delivery · The shop's rider", ...versions.map((item) => `1 × ${item.product_name} · ${item.variant_label}`)]) {
    expect(reviewed.includes(words), `the review does not say "${words}": ${reviewed}`);
  }
  expect(!reviewed.includes('changed just now'), 'the review calls the total new that stood there before');
  const total = await main(page).locator('p', { hasText: 'Grand total' }).last().innerText();
  expect(total.includes(birr(goods + fee)), `the grand total is not ${birr(goods + fee)}: ${total}`);
  await checkAccessibility(page, 'checkout, at the review (en)');
  await shot(page, 'review');
  // Another address or another delivery is another order: the review of before
  // goes, and what stands beside it is reviewed again.
  const chosenAnew = async (other, back, what) => {
    await other.check();
    await review.waitFor({ state: 'detached', timeout: 5_000 }).catch(() => { throw new Error(`another ${what} keeps the review of before`); });
    await back.check();
    await soFar.getByRole('button', { name: 'Review' }).tap();
    await review.waitFor();
  };
  const collect = main(page).getByLabel(/Collect at the shop/);
  await chosenAnew(collect, rider, 'delivery');
  // Another way while the price is asked: its answer comes too late.
  let release;
  const chosen = new Promise((go) => { release = go; });
  await collect.check();
  await page.route('**/api/v1/checkout/quote?*', async (route) => {
    await chosen;
    await route.continue();
  }, { times: 1 });
  await soFar.getByRole('button', { name: 'Review' }).tap();
  await soFar.getByRole('button', { name: 'Checking prices…' }).waitFor();
  await rider.check();
  release();
  await soFar.getByRole('button', { name: 'Review' }).waitFor();
  expect((await review.count()) === 0, 'the review of a way that is not chosen any more has come after all');
  // Another total than the one that stood there: said, not passed over.
  await page.route('**/api/v1/checkout/quote?*', async (route) => {
    const response = await route.fetch();
    const quote = await response.json();
    await route.fulfill({ response, json: { ...quote, grand_total_santim: quote.grand_total_santim + 50_00 } });
  }, { times: 1 });
  await soFar.getByRole('button', { name: 'Review' }).tap();
  await main(page).getByRole('alert').filter({ hasText: 'A price or fee changed just now. This is the new total.' }).waitFor();
  // The connection drops; then something else is chosen: "Try again" goes by
  // that, not by what was chosen when it failed.
  const keys = [];
  page.on('request', (sent) => {
    if (sent.method() === 'POST' && new URL(sent.url()).pathname === '/api/v1/checkout') keys.push(sent.postDataJSON().idempotency_key);
  });
  await main(page).getByLabel('telebirr').check();
  cutOff = true;
  await page.route('**/api/v1/checkout?*', (route) => route.abort('connectionfailed'));
  await page.getByRole('button', { name: 'Place order' }).tap();
  const again = main(page).getByRole('button', { name: 'Try again' });
  await again.waitFor();
  await checkAccessibility(page, 'checkout, without a connection (en)');
  await chosenAnew(addresses.nth(1), addresses.first(), 'address');
  await page.getByRole('button', { name: 'Place order' }).tap();
  await again.waitFor();
  await page.unroute('**/api/v1/checkout?*');
  cutOff = false;
  await main(page).getByLabel('Cash at the door').check();
  await again.tap();
  await page.waitForURL(/\/en\/orders\/[0-9a-f-]{36}$/);
  // What is asked for twice is one order; what was reviewed again, another.
  expect(keys.length === 3 && keys[0] !== keys[1] && keys[1] === keys[2], `the keys that keep an order from being placed twice: ${keys.join(', ')}`);
  await readOut(page, 'is placed.', 'after the order');
  await cartSays(page, null, 'after the order');
  const orderUrl = page.url();
  const order = async () => (await call('GET', `/api/v1/me/orders/${orderUrl.split('/').at(-1)}?lang=en`)).body;
  const placed = await order();
  const part = placed.seller_orders[0];
  expect(part.payment_method === 'cash', `"Try again" ordered with the payment chosen before: ${part.payment_method}`);
  console.log(`4 checkout: the first address brings the rider, "Review" saves the second; four steps, ${birr(goods)} and ${birr(fee)} for the way, the same total at the review; after a lost connection "Try again" goes by what is chosen now; ordered as ${placed.code}`);

  // 5. The order in the buyer's account.
  expect(same(await steps(page, 'Where this order is'), [['Ordered', 'now'], ['Confirmed', 'next'], ['Packed', 'next'], ['On the way', 'next'], ['Received', 'next']]), `the order's steps: ${JSON.stringify(await steps(page, 'Where this order is'))}`);
  await until(page, (code) => document.title.includes(code), placed.code, "the order's code is not in the browser's tab");
  await fits(page, 'the order');
  await checkAccessibility(page, 'an order that waits for the shop (en)');
  await page.goto(menu);
  expect((await tile(page, 'To receive')) === '1' && (await tile(page, 'To review')) === null, 'the menu does not count the order');
  await shot(page, 'menu');
  await main(page).getByRole('link', { name: /To receive$/ }).tap();
  await page.waitForURL(/show=to_receive/);
  const listed = main(page).locator('li a', { hasText: placed.code });
  await listed.waitFor();
  expect((await listed.innerText()).includes(birr(placed.grand_total_santim)) && (await listed.innerText()).includes(part.store_name), `the order in the list: ${await listed.innerText()}`);
  expect((await main(page).getByRole('navigation', { name: 'Which orders to show' }).locator('[aria-current=page]').innerText()).startsWith('To receive'), 'the list does not say which one it is');
  await checkAccessibility(page, 'the orders to receive (en)');
  await page.getByRole('banner').getByRole('button', { name: 'Menu' }).tap();
  await page.locator('dialog#side-menu').getByRole('link', { name: 'አማርኛ' }).tap();
  await page.waitForURL(`${BASE}/am/orders?show=to_receive`, { timeout: 5_000 }).catch(() => { throw new Error(`the other language opens another list: ${page.url()}`); });
  await page.goto(`${BASE}/am/orders`);
  await checkAccessibility(page, 'all orders (am)');
  await page.goto(`${BASE}/am/account?show=menu`);
  await fits(page, 'the menu (am)');
  await checkAccessibility(page, 'the menu of the account (am)');
  // Nothing is left to buy: said at once, also at checkout.
  for (const path of ['/cart', '/checkout']) {
    await page.goto(`${BASE}/en${path}`);
    await main(page).getByText('Your cart is empty.').waitFor();
  }
  console.log('5 the account counts one order to receive; the list and the order say where it is; the empty cart says so, also at checkout');

  // 6. The shop's owner.
  const shopContext = await browser.newContext(PHONE);
  const shop = await shopContext.newPage();
  watch(shop, 'shop');
  await shop.goto(`${BASE}/en/sign-in?next=/en/account?show=menu`);
  await signIn(shop, SHOPS[pair.store]);
  await shop.waitForURL(menu);
  await place(shop, 'Seller centre').tap();
  await shop.waitForURL(/\/en\/seller\/[0-9a-f-]{36}$/);
  const overview = shop.url();
  const shopCalls = caller(shop);
  const own = `/api/v1/seller/${overview.split('/').at(-1)}`;
  const summary = async () => (await shopCalls('GET', `${own}/summary`)).body;
  /** The four numbers on the page, and what stands under each. */
  const now = async () => {
    await shop.goto(overview);
    return main(shop).locator('section[aria-labelledby=shop-now] li a').evaluateAll((tiles) => tiles.map((el) => ({ label: el.querySelector('.group-hover\\:underline').textContent, value: el.querySelector('.price').textContent, note: el.lastElementChild.textContent, href: new URL(el.href).pathname + new URL(el.href).search, y: el.getBoundingClientRect().bottom })));
  };
  const agrees = (tiles, facts, when) => {
    const said = tiles.map(({ label, value }) => [label, value]);
    const counted = [['New orders', String(facts.orders.new)], ['Orders to prepare', String(facts.orders.to_prepare)], ["This month's sales", birr(facts.sales.value_santim)], ['Fees and bills', birr(facts.fees.to_pay_santim)]];
    expect(same(said, counted), `${when}: the seller centre says ${JSON.stringify(said)} and the API ${JSON.stringify(counted)}`);
  };
  const before = await summary();
  const first = await now();
  agrees(first, before, 'before the answer');
  // In its last hour the minutes, before that the time of day: at night a shop
  // answers in the morning. And one order, or the first of several.
  expect(before.orders.new >= 1 && /^((Answer|The first) within \d+ min|Answer (the first )?by .*\d:\d\d)$/.test(first[0].note), `the new order does not say until when: ${first[0].note}`);
  expect(first.every(({ y }) => y < 700), `the summary does not come first: ${first.map(({ y }) => y)}`);
  const base = new URL(overview).pathname;
  expect(same(first.map(({ href }) => href), [`${base}/orders?tab=placed`, `${base}/orders?tab=confirmed`, `${base}/performance`, `${base}/bills`]), `the numbers lead to ${first.map(({ href }) => href)}`);
  const quick = await main(shop).locator('section[aria-labelledby=quick] a').evaluateAll((links) => links.map((el) => [el.textContent.trim(), new URL(el.href).pathname]));
  expect(same(quick.map(([, href]) => href), [`${base}/listings/new`, `${base}/offers/new`, `${base}/orders`, `${base}/bills`]), `what a shop does most: ${JSON.stringify(quick)}`);
  await fits(shop, 'the seller centre');
  await shot(shop, 'seller-centre');
  await checkAccessibility(shop, 'the seller centre (en)');
  await main(shop).locator('section[aria-labelledby=shop-now] a').first().tap();
  await shop.waitForURL(/orders\?tab=placed/);
  await main(shop).getByRole('link', { name: new RegExp(placed.code) }).tap();
  const accept = shop.getByRole('button', { name: 'Accept the order' });
  await inSight(shop, accept, '"Accept the order"');
  const rests = between(shop, () => [...document.querySelectorAll('main button')].some((one) => one.textContent === 'Mark as packed'), () => [...document.querySelectorAll('main button:enabled')].some((one) => one.textContent === 'Mark as packed'));
  await tapTwice(shop, accept);
  await main(shop).getByText('Confirmed by the shop').first().waitFor();
  const rested = await rests;
  expect(rested >= 700, `"Mark as packed" takes a tap ${rested} ms after it has come to stand where "Accept the order" stood`);
  await main(shop).getByRole('status').filter({ hasText: 'Done. Status now: Confirmed by the shop' }).waitFor();
  const shopOrder = shop.url();
  const state = (await shopCalls('GET', `${own}/orders/${shopOrder.split('/').at(-1)}`)).body.status;
  expect(state === 'confirmed', `the second tap on "Accept the order" has made it ${state}`);
  const accepted = await summary();
  expect(accepted.orders.new === before.orders.new - 1 && accepted.orders.to_prepare === before.orders.to_prepare + 1, `after the answer: ${JSON.stringify(accepted.orders)}`);
  agrees(await now(), accepted, 'after the answer');
  await shop.goto(shopOrder);
  await inSight(shop, shop.getByRole('button', { name: 'Mark as packed' }), '"Mark as packed"');
  await shop.getByRole('button', { name: 'Mark as packed' }).tap();
  await readOut(shop, 'Done. Status now: ', 'after the order was packed');
  await shop.getByRole('button', { name: 'Send with a rider' }).tap();
  await shop.fill('input[name=name]', 'Demo Rider');
  await shop.locator('form button[type=submit]').tap();
  await main(shop).getByText('On the way').first().waitFor();
  agrees(await now(), { ...accepted, orders: { ...accepted.orders, to_prepare: before.orders.to_prepare } }, 'after it was sent');
  await page.goto(orderUrl);
  expect(same((await steps(page, 'Where this order is')).map(([, state]) => state), ['done', 'done', 'done', 'now', 'next']), `an order on its way: ${JSON.stringify(await steps(page, 'Where this order is'))}`);
  await checkAccessibility(page, 'an order on its way (en)');
  await page.goto(orderUrl);
  await inSight(page, main(page).locator('p.price.text-4xl'), 'the code for the goods');
  const code = (await main(page).locator('p.price.text-4xl').innerText()).trim();
  await shop.goto(shopOrder);
  await shop.getByRole('button', { name: "Enter the buyer's code" }).tap();
  // The wrong code first. Nothing on the page has changed, so nothing has to
  // be waited for: the shop can type the right one at once.
  await shop.fill('input[name=code]', code === '000000' ? '111111' : '000000');
  const freeAgain = between(shop, () => document.querySelector('main [role=alert]'), () => document.querySelector('main form button[type=submit]:enabled'));
  await shop.locator('form button[type=submit]').tap();
  const waited = await freeAgain;
  expect(waited < 800, `after a wrong code the shop has to wait ${waited} ms before it can try again`);
  await shop.fill('input[name=code]', code);
  await shop.locator('form button[type=submit]').tap();
  await main(shop).getByText('Delivered').first().waitFor();
  console.log(`6 the shop: ${before.orders.new} new and ${before.orders.to_prepare} to prepare first, each number leading to its list; the order answered, packed, sent and handed over, and the numbers with it`);

  // 7. The buyer has the goods.
  await page.reload();
  await page.getByRole('button', { name: 'The goods are right' }).tap();
  await main(page).getByText('Completed').first().waitFor();
  await page.goto(menu);
  expect((await tile(page, 'To receive')) === null && (await tile(page, 'To review')) === '2', `after the goods: to receive ${await tile(page, 'To receive')}, to review ${await tile(page, 'To review')}`);
  await main(page).getByRole('link', { name: /To review$/ }).tap();
  await page.waitForURL(`${BASE}/en/reviews`);
  await main(page).getByText(part.items[0].title).first().waitFor();
  await checkAccessibility(page, 'the phones to review (en)');
  await shot(page, 'to-review');
  const sold = await summary();
  expect(sold.sales.completed === before.sales.completed + 1 && sold.sales.value_santim === before.sales.value_santim + goods, `this month's sales: ${JSON.stringify(before.sales)} then ${JSON.stringify(sold.sales)}`);
  agrees(await now(), sold, 'after the sale');
  for (const [path, amount] of [['performance', birr(sold.sales.value_santim)], ['bills', birr(sold.fees.month_santim)]]) {
    await shop.goto(`${overview}/${path}`);
    await main(shop).getByText(amount, { exact: true }).first().waitFor();
  }
  const toRate = main(page).locator('section[aria-labelledby=pending] li').first();
  for (const what of ['product_rating', 'seller_rating']) await toRate.locator(`label:has(input[name=${what}][value="5"])`).tap();
  await toRate.getByRole('button', { name: 'Send review' }).tap();
  await main(page).getByRole('status').filter({ hasText: 'Your review is saved.' }).waitFor();
  await readOut(page, 'Your review is saved.', 'after a review');
  await page.goto(menu);
  expect((await tile(page, 'To review')) === '1', `after one review: to review ${await tile(page, 'To review')}`);
  console.log(`7 the goods are right: nothing to receive, two phones to review, one of them rated; the shop's sales of the month grew by ${birr(goods)}, on the page of its figures too`);

  // 8. What only the cart puts right: a new price, then nothing left.
  const [offer] = pair.offers;
  const theirs = `${own}/offers/${offer.id}`;
  const shelf = (await shopCalls('GET', theirs)).body;
  const dearer = offer.price_santim + 10_00;
  const setPrice = async (price_santim) => expect((await shopCalls('PATCH', theirs, { price_santim })).status === 200, 'the shop could not change its price');
  const setStock = async (on_hand) => expect((await shopCalls('PUT', `${theirs}/stock`, { on_hand })).status === 200, 'the shop could not count its stock');
  expect((await call('PUT', `/api/v1/cart/items/${offer.id}`, { quantity: 1 })).status === 200, 'the cart refused a phone');
  await setPrice(dearer);
  const toCart = main(page).getByRole('link', { name: 'Go to your cart' });
  /** The one way on is the cart's, and it stands in the bar. */
  const cartFirst = async (when) => {
    await bar.getByRole('link', { name: 'Go to your cart' }).waitFor();
    expect((await toCart.count()) === 1 && (await main(page).getByRole('button', { name: /Review|Place order/ }).count()) === 0, `${when}: checkout offers another way on than the cart`);
    await checkAccessibility(page, `checkout, ${when} (en)`);
  };
  const toCheckout = async () => {
    await main(page).getByRole('link', { name: 'Continue to checkout' }).tap();
    await page.waitForURL(`${BASE}/en/checkout`);
    await rider.check();
    await main(page).getByLabel('Cash at the door').check();
  };
  const toReview = async () => {
    await toCheckout();
    const asked = keys.length;
    await tapTwice(page, soFar.getByRole('button', { name: 'Review' }));
    await review.waitFor();
    await page.waitForTimeout(1200);
    expect(keys.length === asked, 'the second of two quick taps on "Review" has ordered');
  };
  const { product_name: phone } = versions.find((item) => item.offer_id === offer.id);
  /** Which phone it is, and both prices, in the place of the button. */
  const rises = (from, to) => bar.getByRole('alert').filter({ hasText: `${phone}: The price changed from ${birr(from)} to ${birr(to)}.` }).waitFor();
  await page.goto(`${BASE}/en/checkout`);
  await rises(offer.price_santim, dearer);
  await cartFirst('with a new price');
  await shot(page, 'checkout-new-price');
  await toCart.tap();
  await page.waitForURL(`${BASE}/en/cart`);
  await main(page).getByText(birr(offer.price_santim)).first().waitFor();
  expect((await main(page).getByRole('link', { name: 'Continue to checkout' }).count()) === 0, 'the cart leads on before the new price is accepted');
  await main(page).getByRole('button', { name: 'Accept the new prices' }).tap();
  await until(page, (price) => document.querySelector('.buy-bar')?.textContent.includes(price), birr(dearer), 'the cart does not come to the new price');
  await readOut(page, 'The new prices are accepted.', 'after the new price was accepted');
  // It rises again while checkout is open: said at "Review", before anything
  // is ordered. Then it is what it was.
  await toCheckout();
  await setPrice(dearer + 10_00);
  await soFar.getByRole('button', { name: 'Review' }).tap();
  await rises(dearer, dearer + 10_00);
  await cartFirst('with a price that has just risen');
  await setPrice(dearer);
  await toCart.tap();
  await page.waitForURL(`${BASE}/en/cart`);
  await toReview();
  const setRider = async (sent) => expect((await shopCalls('PATCH', theirs, { delivers_by_seller_rider: sent })).status === 200, 'the shop could not change how it delivers');
  await setRider(false);
  await page.getByRole('button', { name: 'Place order' }).tap();
  await main(page).getByRole('alert').filter({ hasText: "does not offer this any more: The shop's rider. Chosen now: Collect at the shop." }).waitFor();
  expect((await collect.isChecked()) && (await review.count()) === 0, 'what is chosen now is not what checkout says');
  await setRider(true);
  await page.goto(`${BASE}/en/cart`);
  await toReview();
  await setStock(shelf.reserved);
  await page.getByRole('button', { name: 'Place order' }).tap();
  await main(page).getByRole('alert').first().waitFor();
  await cartFirst('sold out');
  await shot(page, 'checkout-sold-out');
  await setStock(shelf.on_hand);
  await toCart.tap();
  await page.waitForURL(`${BASE}/en/cart`);
  await toReview();
  // The buyer turns to the address in the other sub-city while the order is on
  // its way, and then it is refused: the page stands for that address and can
  // be reviewed, and the review says what has changed.
  let arrive;
  const turned = new Promise((go) => { arrive = go; });
  await page.route('**/api/v1/checkout?*', async (route) => {
    await turned;
    await route.continue();
  }, { times: 1 });
  await page.getByRole('button', { name: 'Place order' }).tap();
  await addresses.nth(1).check();
  await rider.waitFor();
  await setStock(shelf.reserved);
  arrive();
  await soFar.getByRole('button', { name: 'Review' }).tap();
  await bar.getByRole('alert').filter({ hasText: `${phone}: ` }).waitFor();
  await setStock(shelf.on_hand);
  await page.goto(`${BASE}/en/cart`);
  await toReview();
  // This order arrives, its answer does not; and then the buyer chooses
  // another way. What was ordered is not forgotten, and not ordered again.
  cutOff = true;
  await page.route('**/api/v1/checkout?*', async (route) => {
    await route.fetch();
    await route.abort('connectionfailed');
  });
  await page.getByRole('button', { name: 'Place order' }).tap();
  await again.waitFor();
  await page.unroute('**/api/v1/checkout?*');
  cutOff = false;
  await collect.check();
  await soFar.getByRole('button', { name: 'Review' }).tap();
  await page.waitForURL(/\/en\/orders\/[0-9a-f-]{36}$/);
  await setPrice(offer.price_santim);
  const secondUrl = page.url();
  const second = (await call('GET', `/api/v1/me/orders/${secondUrl.split('/').at(-1)}?lang=en`)).body;
  expect(second.items_total_santim === dearer, `the second order is not at the new price: ${second.items_total_santim}`);
  const ordered = (await call('GET', '/api/v1/me/orders?lang=en')).body.map((one) => one.code);
  expect(same(ordered, [second.code, placed.code]) && second.seller_orders[0].delivery_method === 'seller_rider', `after a lost answer: ${ordered.join(', ')}, by ${second.seller_orders[0].delivery_method}`);
  const waiting = `${overview}/orders/${second.seller_orders[0].id}`;
  console.log(`8 a price that rose to ${birr(dearer)} in the cart, then to ${birr(dearer + 10_00)} at the review, then a phone that was sold out at the last step: checkout says so and leads to the cart, and nowhere else; a rider that is gone is named; then ordered as ${second.code}, once, although the answer was lost`);

  // 9. The team, an offer, and a listing's photos.
  const helper = `923${randomInt(100000, 1000000)}`;
  await shop.goto(`${overview}/team`);
  await shop.getByLabel('Phone number').fill(`0${helper}`);
  await shop.locator('select[name=role]').selectOption('manager');
  await shop.getByRole('button', { name: 'Add to the team' }).tap();
  const member = main(shop).locator('li', { hasText: helper });
  const team = await (async () => { await member.waitFor(); return main(shop).locator('li').count(); })();
  const remove = member.getByRole('button', { name: 'Remove from the team' });
  await tapTwice(shop, remove);
  await member.waitFor({ state: 'detached' });
  const gone = `+251${helper} is no longer in the team.`;
  await main(shop).getByRole('status').filter({ hasText: gone }).waitFor();
  await checkAccessibility(shop, 'the team, somebody just removed (en)');
  await shop.getByRole('button', { name: 'Add again' }).tap();
  await member.waitFor();
  await readOut(shop, `+251${helper} is in the team again.`, 'after somebody was put back');
  expect((await main(shop).locator('li').count()) === team, 'the second tap has removed somebody else');
  await remove.tap();
  await member.waitFor({ state: 'detached' });
  await readOut(shop, gone, 'after somebody was removed');
  // A version that others sell and this shop does not: for a moment it does.
  const sells = (await shopCalls('GET', `${own}/offers?lang=en`)).body.map((one) => one.variant_id);
  const wantedOffer = await (async () => {
    for (const { slug, name } of (await call('GET', '/api/v1/search?q=&lang=en&limit=50')).body.results) {
      const { offers } = (await call('GET', `/api/v1/catalog/products/${slug}/offers`)).body;
      const other = offers.find((one) => one.condition === 'new' && !sells.includes(one.variant_id));
      // What two shops sell is in the catalogue, no shop's own listing.
      if (other && new Set(offers.map((one) => one.store_slug)).size > 1) return { slug, name, ...other };
    }
    throw new Error('the demo shop sells everything there is');
  })();
  await shop.goto(`${overview}/offers/new?product=${wantedOffer.slug}`);
  await shop.locator('select[name=variant_id]').selectOption(wantedOffer.variant_id);
  await shop.getByLabel('Price in birr').fill(String(wantedOffer.price_santim / 100));
  await shop.getByLabel('How many you have').fill('1');
  await shop.getByRole('button', { name: 'Publish the offer' }).tap();
  await shop.waitForURL(`${overview}/offers`);
  await readOut(shop, `Offer added: ${wantedOffer.name}`, 'after an offer was added');
  await checkAccessibility(shop, 'the offers, one just added (en)');
  const added = (await shopCalls('GET', `${own}/offers?lang=en`)).body.filter((one) => one.variant_id === wantedOffer.variant_id);
  expect(added.length === 1 && (await shopCalls('DELETE', `${own}/offers/${added[0].id}`)).status === 200, 'the offer could not be taken back');
  const category = await (async () => {
    const all = (list) => list.flatMap((one) => [one, ...all(one.children ?? [])]);
    return all((await shopCalls('GET', '/api/v1/catalog/categories')).body).find((one) => one.slug === 'handmade-and-crafts').id;
  })();
  const listing = await shop.evaluate(async ([path, words]) => {
    const photo = async (colour) => {
      const canvas = document.createElement('canvas');
      Object.assign(canvas, { width: 640, height: 480 });
      const pen = canvas.getContext('2d');
      pen.fillStyle = colour;
      pen.fillRect(0, 0, 640, 480);
      return new Promise((done) => canvas.toBlob(done, 'image/png'));
    };
    const body = new FormData();
    body.append('listing', JSON.stringify(words));
    body.append('photos', await photo('#0b4f3a'), 'one.png');
    body.append('photos', await photo('#8fc4ae'), 'two.png');
    const csrf = decodeURIComponent((document.cookie.split('; ').find((c) => c.startsWith('markx_csrf=')) || '=').split('=')[1]);
    const r = await fetch(path, { method: 'POST', headers: { 'X-MarkX-Client': 'web', 'X-CSRF-Token': csrf }, body });
    return { status: r.status, body: await r.json() };
  }, [`${own}/listings?lang=en`, { category_id: category, title_en: `Demo basket ${helper}`, description_en: 'A basket made by hand (DEMO).', price_santim: 45_000, quantity: 1, offers_shop_collection: true, accepts_banned_list: true }]);
  expect(listing.status === 201, `a listing with two photos: ${listing.status} ${JSON.stringify(listing.body)}`);
  const listingPage = `${overview}/listings/${listing.body.product_id}`;
  await shop.goto(listingPage);
  const photos = main(shop).locator('section[aria-labelledby=listing-photos] li');
  const removePhoto = photos.first().getByRole('button', { name: 'Remove photo' });
  await tapTwice(shop, removePhoto);
  await shop.waitForTimeout(1500);
  expect((await photos.count()) === 2 && (await shopCalls('GET', `${own}/listings/${listing.body.product_id}?lang=en`)).body.photos.length === 2, 'two quick taps have removed a photo');
  await shop.getByRole('button', { name: 'Keep it' }).tap();
  await until(shop, () => document.activeElement?.textContent === 'Remove photo', null, 'after "Keep it" the keyboard is not back on the button');
  await removePhoto.tap();
  await until(shop, () => document.activeElement?.textContent === 'Keep it', null, 'the question does not begin at "Keep it"');
  await checkAccessibility(shop, 'a photo of a listing, asked about (en)');
  await shot(shop, 'photo-asked');
  await shop.getByRole('button', { name: 'Yes, remove it' }).tap();
  await readOut(shop, 'The photo was removed.', 'after a photo was removed');
  await until(shop, () => document.querySelectorAll('section[aria-labelledby=listing-photos] li').length === 1, null, 'the photo is still there');
  expect((await main(shop).getByRole('button', { name: 'Remove photo' }).count()) === 0, 'the last photo can be removed');
  console.log(`9 of two quick taps the second does nothing, on the team and on a photo; somebody put back into the team, an offer of ${wantedOffer.slug} named above the list, and a photo removed after the question`);

  // 10. As a guest: first with nothing, then with something in the cart.
  const visitor = await browser.newContext(PHONE);
  const guest = await visitor.newPage();
  watch(guest, 'guest');
  await guest.goto(`${BASE}/en/checkout/guest`);
  await main(guest).getByText('Your cart is empty.').waitFor();
  expect((await caller(guest)('PUT', `/api/v1/cart/items/${pair.offers[0].id}`, { quantity: 1 })).status === 200, 'a visitor could not fill the cart');
  for (const lang of ['am', 'en']) {
    await guest.goto(`${BASE}/${lang}/checkout/guest`);
    await guest.locator('[data-so-far]').waitFor();
    await guest.locator('select[name=area]').selectOption(area);
    await guest.locator('main input[type=radio][name^=delivery]').first().waitFor();
    await fits(guest, `checkout as a guest (${lang})`);
    await checkAccessibility(guest, `checkout as a guest, with a phone in the cart (${lang})`);
    await shot(guest, `guest-${lang}`);
  }
  await guest.locator('input[name=recipient]').fill(NAME);
  await guest.locator('input[name=phone]').fill('0911');
  await guest.locator('input[name=landmark]').fill('Beside the demo bakery');
  await guest.getByRole('button', { name: /Review/ }).tap();
  await main(guest).getByRole('alert').filter({ hasText: 'Enter an Ethiopian mobile number.' }).waitFor();
  expect(await guest.locator('input[name=phone]').evaluate((field) => field === document.activeElement), 'the guest is not taken back to the number');
  await guest.locator('input[name=phone]').fill(BUYER);
  await main(guest).getByRole('alert').waitFor({ state: 'detached' });
  // Other details are another order, for a guest too; and after a lost
  // connection "Try again" orders. (An order that goes through is in
  // guest-checkout.mjs: here nothing leaves the phone.)
  const toGuestReview = async () => {
    await guest.getByRole('button', { name: /Review/ }).tap();
    await main(guest).getByRole('heading', { name: '4. Review and place the order' }).waitFor();
  };
  await toGuestReview();
  await guest.locator('input[name=landmark]').fill('Behind the demo school');
  await main(guest).getByRole('heading', { name: '4. Review and place the order' }).waitFor({ state: 'detached', timeout: 5_000 }).catch(() => { throw new Error("a guest's other address keeps the review of before"); });
  await toGuestReview();
  let sent = 0;
  cutOff = true;
  await guest.route('**/api/v1/checkout/guest?*', (route) => { sent += 1; return route.abort('connectionfailed'); });
  await guest.getByRole('button', { name: 'Place order' }).tap();
  await main(guest).getByRole('button', { name: 'Try again' }).tap();
  for (let n = 0; n < 50 && sent < 2; n += 1) await guest.waitForTimeout(100);
  expect(sent === 2, `"Try again" of a guest has sent the order ${sent} times instead of twice`);
  await main(guest).getByRole('button', { name: 'Try again' }).waitFor();
  cutOff = false;
  // A new price: for a guest too only the cart puts it right.
  await setPrice(dearer);
  await guest.goto(`${BASE}/en/checkout/guest`);
  await guest.locator('.buy-bar').getByRole('link', { name: 'Go to your cart' }).waitFor();
  expect((await main(guest).getByRole('button', { name: /Review|Place order/ }).count()) === 0, "a guest's checkout offers another way on than the cart");
  await setPrice(offer.price_santim);
  await caller(guest)('DELETE', '/api/v1/cart');
  await visitor.close();
  console.log('10 checkout as a guest, in both languages: an empty cart says so; a number too short is named, and the message goes once it is changed; other details are reviewed again, "Try again" orders, and a new price leads to the cart');

  // 11. Without a script, narrow, with large letters, in between, and wide.
  const buyerState = await context.storageState();
  const ownerState = await shopContext.storageState();
  expect((await call('PUT', `/api/v1/cart/items/${pair.offers[0].id}`, { quantity: 1 })).status === 200, 'the cart refused a phone');
  const buyerPages = ['/account?show=menu', '/account?show=addresses', '/account?show=security', '/account?show=messages', '/account?show=language', '/account?show=help', '/account', '/orders', '/reviews', new URL(orderUrl).pathname.slice(3), new URL(secondUrl).pathname.slice(3), '/cart', '/checkout'];
  const ownerPages = ['', '/orders?tab=placed', '/orders?tab=done', new URL(waiting).pathname.slice(base.length), '/offers', '/listings', new URL(listingPage).pathname.slice(base.length), '/performance', '/bills', '/store', '/team'].map((path) => `${base.slice(3)}${path}`);
  const plain = { viewport: PHONE.viewport, javaScriptEnabled: false };
  for (const [who, state, path, words] of [
    ['buyer', buyerState, '/en/account?show=menu', NAME],
    ['buyer', buyerState, '/en/account?show=addresses', 'Beside the demo bakery'],
    ['buyer', buyerState, '/en/orders', placed.code],
    ['owner', ownerState, base, 'New orders'],
  ]) {
    const without = await browser.newContext({ ...plain, storageState: state });
    const still = await without.newPage();
    expect((await still.goto(`${BASE}${path}`)).status() === 200 && (await still.locator('main').innerText()).includes(words), `${who}, without a script: ${path} does not say ${words}`);
    await without.close();
  }
  const offered = (await shopCalls('GET', `${own}/offers?lang=en`)).body.map((one) => one.product_name);
  const names = [...new Set([...offered, part.store_name, NAME, 'Beside the demo bakery'])];
  let longNames = 0;
  for (const [what, width, letters] of [['at 320 pixels', 320, 1], ['with letters twice as large', 360, 2]]) {
    await Promise.all([['buyer', buyerState, buyerPages], ['owner', ownerState, ownerPages]].map(async ([who, state, paths]) => {
      const small = await browser.newContext({ ...PHONE, viewport: { width, height: 800 }, storageState: state });
      const view = await small.newPage();
      watch(view, `${who} ${what}`);
      if (letters > 1) await (await small.newCDPSession(view)).send('Page.setFontSizes', { fontSizes: { standard: 16 * letters, fixed: 13 * letters } });
      for (const lang of ['en', 'am']) {
        for (const path of paths) {
          await view.goto(`${BASE}/${lang}${path}`, { waitUntil: 'networkidle' });
          await fits(view, `${who}, ${what}: /${lang}${path}`);
          await unsqueezed(view, `${who}, ${what}: /${lang}${path}`);
          // Every other page is checked in both languages by every-page-a11y.mjs.
          if (width === 320 && lang === 'am' && path.includes('?show=')) await checkAccessibility(view, `/am${path}`);
          if (width === 320 && lang === 'en') longNames += await fitsLongNames(view, `${who}, ${what}: /en${path}`, names);
        }
      }
      await small.close();
    }));
  }
  expect(longNames > 30, `only ${longNames} names on ${buyerPages.length + ownerPages.length} pages`);
  // On a tablet the shop's screens stand beside every page, and no bar below.
  const tablet = await browser.newContext({ viewport: { width: 768, height: 1024 }, hasTouch: true, isMobile: true, storageState: ownerState });
  const slate = await tablet.newPage();
  watch(slate, 'owner on a tablet');
  for (const path of ['en', 'am'].flatMap((lang) => ownerPages.map((page) => `/${lang}${page}`))) {
    await slate.goto(`${BASE}${path}`, { waitUntil: 'networkidle' });
    const beside = await slate.getByRole('navigation').filter({ has: slate.locator(`a[href$="${base.slice(3)}/legal"]`) }).first().boundingBox();
    expect(beside && beside.x + beside.width <= (await slate.locator('main').boundingBox()).x, `on a tablet the shop's screens do not stand beside ${path}: ${JSON.stringify(beside)}`);
    expect(!(await slate.locator('.bottom-bar').isVisible()), `${path}: a bar at the bottom of a tablet`);
    const beyond = await slate.locator('main .rail a').evaluateAll((views) => views.filter((view) => view.getBoundingClientRect().right > document.documentElement.clientWidth).map((view) => view.textContent));
    expect(beyond.length === 0, `${path}: a tablet does not show the view ${beyond.join(', ')}`);
    await fits(slate, `on a tablet: ${path}`);
  }
  await tablet.close();
  // Held sideways a phone has no room for a bar that stays.
  const sideways = await browser.newContext({ ...PHONE, viewport: { width: 780, height: 360 }, storageState: buyerState });
  const low = await sideways.newPage();
  for (const path of ['/en/cart', '/en/checkout']) {
    await low.goto(`${BASE}${path}`);
    await low.locator('.buy-bar').waitFor();
    expect((await low.locator('.buy-bar').evaluate((el) => getComputedStyle(el).position)) === 'static', `${path}, sideways: the bar covers the page`);
  }
  await sideways.close();
  const sparing = await browser.newContext({ ...PHONE, extraHTTPHeaders: { 'Save-Data': 'on' }, storageState: buyerState });
  const light = await sparing.newPage();
  for (const path of ['/en/orders', new URL(orderUrl).pathname, '/en/reviews', '/en/cart', '/en/checkout']) {
    await light.goto(`${BASE}${path}`, { waitUntil: 'networkidle' });
    expect((await light.locator('main img').count()) === 0, `${path}: a photo in the light mode`);
  }
  await sparing.close();
  const large = { viewport: { width: 1280, height: 900 } };
  const wideBuyer = await browser.newContext({ ...large, storageState: buyerState });
  const desk = await wideBuyer.newPage();
  watch(desk, 'buyer on a wide screen');
  for (const [path, beside] of [['/en/cart', '.buy-bar'], ['/en/checkout', '[data-so-far]']]) {
    await desk.goto(`${BASE}${path}`, { waitUntil: 'networkidle' });
    const goodsBox = await desk.locator('main section').first().boundingBox();
    const sumBox = await desk.locator(beside).boundingBox();
    expect(sumBox.x >= goodsBox.x + goodsBox.width && sumBox.y < goodsBox.y + goodsBox.height, `${path}: the summary does not stand beside: ${JSON.stringify([goodsBox, sumBox])}`);
    await fits(desk, `${path} on a wide screen`);
    await checkAccessibility(desk, `${path} on a wide screen`);
  }
  await wideBuyer.close();
  const wideOwner = await browser.newContext({ ...large, storageState: ownerState });
  const office = await wideOwner.newPage();
  watch(office, 'owner on a wide screen');
  await office.goto(overview, { waitUntil: 'networkidle' });
  const side = office.getByRole('navigation').filter({ has: office.getByRole('link', { name: 'Bills' }) }).first();
  const sideBox = await side.boundingBox();
  const pageBox = await office.locator('main').boundingBox();
  expect(sideBox && sideBox.x + sideBox.width <= pageBox.x, `the shop's screens do not stand beside the page: ${JSON.stringify([sideBox, pageBox])}`);
  await fits(office, 'the seller centre on a wide screen');
  await checkAccessibility(office, 'the seller centre on a wide screen');
  if (shots) await office.screenshot({ path: join(shots, 'account-seller-centre-wide.png') });
  await wideOwner.close();
  console.log(`11 ${buyerPages.length + ownerPages.length} pages without anything wider than the screen at 320 pixels, there also with names longer than a line (${longNames} of them), and with letters twice as large; four without a script; on a tablet and a wide screen the shop's screens stand beside, on a wide one the summary too; no bar that stays on a phone held sideways, no photo in the light mode`);

  // 12. What the pages weigh.
  const weights = [];
  const toWeigh = [...buyerPages.map((path) => [buyerState, path]), ...ownerPages.map((path) => [ownerState, path])];
  await Promise.all([0, 1, 2].map(async (from) => {
    for (const [state, path] of toWeigh.filter((_, index) => index % 3 === from)) weights.push(await weigh(state, `/am${path}`));
  }));
  weights.sort((a, b) => b.all - a.all);
  const kb = ({ path, all, script }) => `${path.replace(/[0-9a-f-]{36}/g, '…')} ${all.toFixed(1)} KB, script ${script.toFixed(1)} KB`;
  const over = weights.filter(({ all, script }) => all > 210 || script > 170);
  expect(over.length === 0, `over the page-weight budget:\n  ${over.map(kb).join('\n  ')}`);
  console.log(`12 ${weights.length} pages weighed, each within 210 KB before pictures and 170 KB of script; the heaviest: ${weights.slice(0, 3).map(kb).join('; ')}`);

  // 13. The shop declines the second order, and the listing is taken down.
  await call('DELETE', '/api/v1/cart');
  expect((await shopCalls('POST', `${own}/orders/${waiting.split('/').at(-1)}/decline`, { reason: 'The last one is damaged (DEMO).' })).status === 200, 'the shop could not decline');
  await page.goto(secondUrl);
  await main(page).getByText('The last one is damaged (DEMO).').first().waitFor();
  expect((await main(page).getByRole('list', { name: 'Where this order is' }).count()) === 0, 'an order that came to nothing still has steps to come');
  await checkAccessibility(page, 'an order the shop declined (en)');
  await shop.goto(waiting);
  await main(shop).getByText('The last one is damaged (DEMO).').first().waitFor();
  expect(!/You receive/.test(await main(shop).innerText()), 'the shop is told of money that will not come');
  await page.goto(menu);
  expect((await tile(page, 'To receive')) === null, 'an order that came to nothing is still to receive');
  await shop.goto(listingPage);
  const end = main(shop).getByRole('button', { name: 'End this listing' });
  await tapTwice(shop, end);
  await main(shop).getByText('End this listing for good?').waitFor();
  await shop.waitForTimeout(1500);
  expect((await shopCalls('GET', `${own}/listings/${listing.body.product_id}?lang=en`)).body.offer_status === 'active', 'two quick taps have ended the listing');
  await checkAccessibility(shop, 'a listing, asked about before it ends (en)');
  await shop.getByRole('button', { name: 'Keep it' }).tap();
  await until(shop, () => document.activeElement?.textContent === 'End this listing', null, 'after "Keep it" the keyboard is not back on the button');
  await end.tap();
  await shop.getByRole('button', { name: 'Yes, end it' }).tap();
  await readOut(shop, 'This listing has ended and cannot be changed.', 'after a listing was ended');
  await main(shop).locator('form').first().waitFor({ state: 'detached' });
  console.log('13 an order the shop declined: the buyer reads why, nothing is to receive, and the shop reads of no money to come; the listing ended after the question');

  // 14. A problem with the goods. The order they come with is one that arrives
  // late: its answer is lost, the buyer chooses another way and orders again,
  // that answer is lost too, and only then does MarkX have the first. The shop
  // sends it and hands it over by the API alone.
  const done = async (answer, what) => {
    const { status, body } = await answer;
    expect(status < 300, `${what}: ${status} ${JSON.stringify(body)}`);
    return body;
  };
  await done(call('PUT', `/api/v1/cart/items/${offer.id}`, { quantity: 1 }), 'a phone for the third order');
  await page.goto(`${BASE}/en/cart`);
  await toReview();
  const onTheWay = [];
  cutOff = true;
  await page.route('**/api/v1/checkout?*', async (route) => {
    onTheWay.push(route.request().postDataJSON());
    await route.abort('connectionfailed');
  }, { times: 2 });
  await page.getByRole('button', { name: 'Place order' }).tap();
  await again.waitFor();
  await collect.check();
  await soFar.getByRole('button', { name: 'Review' }).tap();
  await review.waitFor();
  await page.getByRole('button', { name: 'Place order' }).tap();
  await again.waitFor();
  cutOff = false;
  const third = await done(call('POST', '/api/v1/checkout?lang=en', onTheWay[0]), 'the order that arrives late');
  await again.tap();
  await page.waitForURL(`${BASE}/en/orders/${third.id}`);
  expect(same(onTheWay.map(({ deliveries: [{ method }] }) => method), ['seller_rider', 'shop_collection']), `the two orders whose answers were lost: ${JSON.stringify(onTheWay)}`);
  const { id: thirdPart } = third.seller_orders[0];
  const theirOrder = `${own}/orders/${thirdPart}`;
  for (const [step, body] of [['confirm'], ['ready'], ['dispatch', { rider_name: 'Demo Rider', rider_phone: null }]]) await done(shopCalls('POST', `${theirOrder}/${step}`, body), step);
  const { seller_orders: [{ handover_code }] } = await done(call('GET', `/api/v1/me/orders/${third.id}?lang=en`), 'the code');
  await done(shopCalls('POST', `${theirOrder}/handover`, { code: handover_code }), 'the goods');
  const { problems } = (await summary()).orders;
  await page.goto(`${BASE}/en/orders/${third.id}`);
  await main(page).getByRole('button', { name: 'Report a problem' }).tap();
  await page.locator('select[name=type]').selectOption('damaged');
  await page.getByLabel('Tell us what happened').fill('Demo: the box is torn.');
  await page.getByRole('button', { name: 'Send report' }).tap();
  await main(page).getByText('Demo: the box is torn.').waitFor();
  await readOut(page, 'Done. Status now:', 'after a problem was reported');
  const waits = main(shop).getByRole('link', { name: `A buyer reported a problem: ${third.code}` });
  /** The first thing the shop reads, in the seller centre and above its orders. */
  const named = async () => {
    for (const path of [overview, `${overview}/orders`]) {
      await shop.goto(path);
      if (problems) await main(shop).getByText(`${problems + 1} reported problems wait for your answer.`).waitFor();
      else await inSight(shop, waits, 'the problem');
    }
  };
  await named();
  await fits(shop, 'the orders with a problem');
  await checkAccessibility(shop, 'the orders of a shop, a problem above them (en)');
  await shop.goto(`${overview}/orders/${thirdPart}`);
  const answered = main(shop).getByLabel('Your answer');
  await inSight(shop, main(shop).getByText('Demo: the box is torn.'), "the buyer's words");
  await fits(shop, 'an order with a problem');
  await checkAccessibility(shop, 'an order with a problem (en)');
  await shot(shop, 'problem');
  await answered.fill('Demo: we bring you another one.');
  await tapTwice(shop, main(shop).getByRole('button', { name: 'Send', exact: true }));
  await main(shop).getByRole('status').filter({ hasText: 'Your answer was sent.' }).waitFor();
  await shop.waitForTimeout(1200);
  const { problem } = await done(shopCalls('GET', `${theirOrder}?lang=en`), 'the order with a problem');
  expect(same(problem.messages.map(({ author_type, body }) => [author_type, body]), [['seller', 'Demo: we bring you another one.']]), `the answers to the problem: ${JSON.stringify(problem.messages)}`);
  expect((await summary()).orders.problems === problems, 'a problem the shop has answered still waits for it');
  await shop.goto(overview);
  await main(shop).locator('section[aria-labelledby=shop-now]').waitFor();
  expect((await waits.count()) === 0, 'the seller centre still names a problem that was answered');
  await page.reload();
  await main(page).getByText('Demo: we bring you another one.').waitFor();
  await page.getByLabel('Add a message').fill('Demo: please ring twice.');
  await page.getByRole('button', { name: 'Send message' }).tap();
  await readOut(page, 'Message sent.', 'after a message about a problem');
  await checkAccessibility(page, 'an order with a problem, for the buyer (en)');
  await named();
  const heavy = [await weigh(await context.storageState(), `/am/orders/${third.id}`), await weigh(await shopContext.storageState(), `/am${base.slice(3)}/orders/${thirdPart}`)];
  expect(heavy.every(({ all, script }) => all <= 210 && script <= 170), `over the page-weight budget:\n  ${heavy.map(kb).join('\n  ')}`);
  await done(shopCalls('POST', `${theirOrder}/problem/reply`, { body: 'Demo: we do.' }), 'the last word');
  console.log(`14 an order that arrived late, after another way was chosen, is found again; a problem with ${third.code}: above everything else for the shop until it has answered, and again after the buyer's next message; one answer for two quick taps; its pages: ${heavy.map(kb).join('; ')}`);

  // The refusals the steps ask for, which the browser notes too, each once: a
  // number that is too short (2 and 10), a wrong code (6), a rider that is gone
  // and, twice, a phone that was sold out (8), and a cart that an order whose
  // answer was lost has emptied (8 and 14).
  const [refusedAsTyped, refusedAsItStands] = [/^buyer: .*status of 422/, /^buyer: .*status of 409/];
  for (const asked of [refusedAsTyped, refusedAsTyped, refusedAsTyped, /^shop: .*status of 409/, refusedAsItStands, refusedAsItStands, refusedAsItStands, /^guest: .*status of 422/]) {
    const at = errors.findIndex((line) => asked.test(line));
    if (at >= 0) errors.splice(at, 1);
  }
  expect(errors.length === 0, `errors in the browser:\n  ${errors.join('\n  ')}`);
  console.log('the account, buying and the seller centre: all steps passed');
} finally {
  await browser.close();
}
