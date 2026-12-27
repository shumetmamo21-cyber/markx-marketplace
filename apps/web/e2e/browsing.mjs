// Browsing MarkX in its new form (D-123): the header, the home page, a
// category, search, a product and the cart, in a real browser on a 360-pixel
// phone with a touch screen, against a running API (8000) and web app (3000)
// filled by scripts/seed_demo.py (DEMO data):
//
//   node e2e/browsing.mjs [screenshot-folder]
//
// 1. The header: three lines with no word beside them, the mark, a large
//    search box, the account and the cart as icons with names for a screen
//    reader; no number while the cart is empty.
// 2. The home page: a still banner, the categories with their pictures, then
//    products: popular, newly added, the best prices (cheapest first). Every
//    card has a photo, a name of up to two lines, one shop's price and that
//    shop, and the rating the API gives; prices beside each other stand at
//    the same height; only the photos on the screen are fetched, the others
//    when they come near it, by scrolling or by swiping their row.
// 3. A category: how many products there are, two cards across, and
//    "Filter and sort", a panel that slides up. A tap beside it closes it and
//    never reaches the page behind. What is chosen stands in the page's
//    address and beside the button, goes away with one tap, and is then no
//    longer marked in the panel; "back" and "forward" mark what the page
//    they lead to was asked for.
// 4. Nothing found, an empty cart, a product that is gone and an address
//    that never was: a drawing, words in the page's language and a way on.
//    The search box keeps the words that were searched, and only there; who
//    types again before the page has come keeps theirs. Products are
//    suggested from two letters on. A page past the last one is the last one.
// 5. A product with three photos (listed by the journey as a demo shop, and
//    ended afterwards): only the first is fetched, a swipe brings the next;
//    the price and "Add to cart" stay at the bottom of the screen, low also
//    when there is no connection; the cart's number changes at once, and
//    "Add to cart" once more does not lower it. Where the API does not take
//    the item, the bar says why; "Added to your cart" is said of the version
//    that was added, not of the next one. A link to the offers further
//    down stops below the header. A shop's own page draws the same cards,
//    each opening the version it shows; an area nobody delivers to any more
//    in a product's address takes nothing off its page.
// 6. The cart's number is that of whoever is there: a buyer who signs in, out
//    and in again sees theirs, none, and theirs; a second tab follows.
// 7. While the next page is on its way, its shape is shown in its place,
//    whichever way leads there: a card, the bottom bar, the menu, the header,
//    a search, the filters. "Back" in the meantime takes back the tap and
//    leaves the page one was on, at its place.
// 8. The same pages without any script: a search, the panel and its choices
//    work, every photo can be reached, and an address that never was says so.
// 9. At 320 pixels nothing is wider than the screen, whatever somebody wrote
//    in a review or a shop about its opening hours; on a wide screen the
//    panel stands beside the results with its button in view, and the header
//    says its words; a tablet that is turned, or a keyboard that goes on to
//    the page, leaves no panel open over it; the last links of the page end
//    above the bar with "Add to cart".
// 10. Letters twice as large and a phone held sideways: nothing is wider than
//    the screen, no word is squeezed beside a picture, and the header goes
//    away with the page instead of filling it. By keyboard every choice of the filters is seen when it is reached.
//    In a contrast theme what is chosen, and the search box, can be told.
//
// The pages are checked by axe in English and in Amharic, the panel open
// too. Each run lists one item and ends it again; it orders nothing.
import { spawnSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { mkdirSync } from 'node:fs';
import { createRequire } from 'node:module';
import { join } from 'node:path';

import { checkAccessibility } from './a11y.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const BASE = process.env.MARKX_WEB_ORIGIN || 'http://localhost:3000';
const shots = process.argv[2];
if (shots) mkdirSync(shots, { recursive: true });
const SHOP = '0911000901'; // Merkato Mobile
const TITLE = `Journey photos ${randomInt(100000, 1000000)}`;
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

async function signInByCode(page, phone) {
  await page.goto(`${BASE}/en/sign-in`);
  const call = caller(page);
  const asked = await call('POST', '/api/v1/auth/otp/request', { phone, language: 'en' });
  expect(asked.status === 200 || asked.status === 202, `code for ${phone}: ${asked.status} ${JSON.stringify(asked.body)}`);
  const verified = await call('POST', '/api/v1/auth/otp/verify', { phone, code: await texted(call, phone) });
  expect(verified.status === 200, `sign-in ${phone}: ${verified.status}`);
  return call;
}

/** As a person does it: the number, the code, the button. */
async function signInOnThePage(page, phone) {
  await page.goto(`${BASE}/en/sign-in?next=/en/categories`);
  await page.fill('input[type=tel]', phone);
  await page.getByRole('button', { name: 'Send code' }).tap();
  await page.getByText('We sent a code').waitFor();
  await page.fill('input[name=code]', await texted(caller(page), phone));
  await page.getByRole('button', { name: 'Sign in', exact: true }).tap();
  await page.waitForURL(`${BASE}/en/categories`);
}

const errors = [];
let cutOff = false; // the journey itself has taken the connection away, or refuses
const watch = (page, who) => {
  page.on('console', (m) => {
    if (cutOff && /ERR_CONNECTION_FAILED|409 \(Conflict\)/.test(m.text())) return;
    if (m.type() === 'error' && !/_rsc=|404 \(Not Found\)/.test(m.text())) errors.push(`${who}: ${m.text().slice(0, 140)}`);
  });
  page.on('pageerror', (error) => errors.push(`${who}: ${String(error).slice(0, 140)}`));
};

async function shot(page, name) {
  if (shots) await page.screenshot({ path: join(shots, `browsing-${name}.png`) });
}

async function fits(page, label) {
  // Against `clientWidth`: on a phone a page that is too wide is shown smaller
  // until all of it fits, and `innerWidth` then grows with it.
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(wide <= 0, `${label}: ${wide}px wider than the screen`);
}

/** One word longer than a phone is wide in what people have written: names,
 * reviews, a shop's address and opening hours. Written and measured at once,
 * before the page's own script can put the old words back. */
async function fitsLongWords(page, label) {
  const { written, wide } = await page.evaluate(() => {
    let count = 0;
    for (const el of document.querySelectorAll('main h1, main dd, main header :is(p, span):not(.text-highland), main section[aria-labelledby=reviews] li :is(p, a)')) {
      for (const node of el.childNodes) {
        if (node.nodeType !== Node.TEXT_NODE || node.textContent.trim().length < 4) continue;
        node.textContent = 'Longword'.repeat(9);
        count += 1;
      }
    }
    return { written: count, wide: document.documentElement.scrollWidth - document.documentElement.clientWidth };
  });
  expect(written > 0, `${label}: nothing there that people have written`);
  expect(wide <= 0, `${label}: ${wide}px wider than the screen with a word longer than that`);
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

/** What a product card shows, as a person sees it. */
const readCards = (scope) => scope.locator('li a[href*="/p/"]').evaluateAll((cards) => cards.filter((card) => card.getClientRects().length > 0).map((card) => {
  const name = card.querySelector('.line-clamp-2');
  const image = card.querySelector('img');
  const box = card.getBoundingClientRect();
  return {
    slug: card.getAttribute('href').split('/p/')[1].split('?')[0],
    version: new URL(card.href).searchParams.get('variant'),
    name: name?.textContent.trim(),
    lines: name ? Math.round(name.getBoundingClientRect().height / parseFloat(getComputedStyle(name).lineHeight)) : 0,
    price: card.querySelector('.price')?.textContent.trim() ?? '',
    priceAt: card.querySelector('.price') ? Math.round(card.querySelector('.price').getBoundingClientRect().y - box.y) : null,
    level: [...card.querySelectorAll('.sr-only')].map((el) => el.textContent).find((words) => /^Level \d seller$/.test(words)) ?? null,
    photo: image ? { loading: image.loading, src: image.getAttribute('src'), below: image.getBoundingClientRect().top - window.innerHeight, beside: image.getBoundingClientRect().left - window.innerWidth } : null,
    text: card.innerText,
    x: Math.round(box.x),
    y: Math.round(box.y + window.scrollY),
    width: Math.round(box.width),
  };
}));

/** Every card has a photo and a name of up to two lines, and says of one
 * offer, the API's (`facts`): its price, its shop, that shop's level, whether
 * the price is an old one, and how many more shops have it; and the rating,
 * if any. A product nobody can order now says that instead of a price, and
 * one that no shop offers any more says that instead of a shop. */
function checkCards(cards, products, facts, where) {
  expect(cards.length > 0, `${where}: no products`);
  for (const card of cards) {
    const { product_id: id } = products.find((product) => product.slug === card.slug) ?? {};
    const known = facts.find((fact) => fact.product_id === id);
    expect(id && known, `${where}: the API says nothing about ${card.slug}`);
    expect(card.photo, `${where}: ${card.name} has no photo`);
    expect(card.name && card.lines >= 1 && card.lines <= 2, `${where}: "${card.name}" takes ${card.lines} lines`);
    const words = known.price_santim === null ? '' : `${known.prices_differ ? 'from ' : ''}ETB ${(known.price_santim / 100).toLocaleString('en')}`;
    expect(card.price === words && card.text.includes('Out of stock') === !words, `${where}: ${card.name} says "${card.price}" instead of "${words || 'Out of stock'}": ${card.text}`);
    expect(card.version === known.variant_id, `${where}: ${card.name} opens version ${card.version} instead of ${known.variant_id}`);
    const shop = known.store_name ?? 'No shop right now';
    expect(card.text.includes(shop), `${where}: ${card.name} does not say its shop, ${shop}: ${card.text}`);
    expect(card.level === (known.store_level >= 2 ? `Level ${known.store_level} seller` : null), `${where}: ${card.name} is sold by level ${known.store_level} and says ${card.level}`);
    const more = known.other_shops;
    expect((card.text.match(/\+\d+ shops?/)?.[0] ?? '') === (more ? `+${more} shop${more > 1 ? 's' : ''}` : ''), `${where}: ${card.name}, ${more} more shops: ${card.text}`);
    expect(card.text.includes('Price not confirmed lately') === Boolean(words && !known.price_is_fresh), `${where}: how old the price of ${card.name} is: ${card.text}`);
    if (known.rating_average) expect(card.text.includes(known.rating_average.toFixed(1)), `${where}: ${card.name} does not show its rating ${known.rating_average}: ${card.text}`);
  }
  // Side by side, that is in one row, the prices stand at one height.
  for (const y of new Set(cards.map((card) => card.y))) {
    const heights = new Set(cards.filter((card) => card.y === y && card.priceAt !== null).map((card) => card.priceAt));
    expect(heights.size <= 1, `${where}: the prices of a row stand at different heights: ${[...heights].join(', ')}`);
  }
}

const panel = (page) => page.locator('#filters');
const openPanel = async (page, words = 'Filter and sort') => {
  await page.getByRole('main').getByRole('button', { name: words }).tap();
  await panel(page).waitFor({ state: 'visible' });
  // It slides: wait until it stands still.
  await panel(page).evaluate((el) => Promise.all(el.getAnimations({ subtree: true }).map((a) => a.finished)));
};
const cartNumber = (page) => page.locator('header [data-cart-count]');
/** The number on the cart as it becomes; `null` is none. */
const cartSays = async (page, items, when) => {
  await page.waitForFunction((wanted) => (document.querySelector('header [data-cart-count]')?.textContent ?? null) === wanted, items, { timeout: 10_000 }).catch(async () => {
    throw new Error(`${when}: the cart says ${(await cartNumber(page).count()) ? await cartNumber(page).innerText() : 'nothing'} instead of ${items ?? 'nothing'}`);
  });
};

/** A finger that moves across an element from right to left. */
async function swipeLeft(page, target) {
  const { x, y, width, height } = await target.boundingBox();
  const touch = await page.context().newCDPSession(page);
  const at = (i) => [{ x: x + width - 30 - i * 20, y: y + height / 2 }];
  await touch.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: at(0) });
  for (let i = 1; i <= 12; i += 1) {
    await touch.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: at(i) });
    await page.waitForTimeout(16);
  }
  await touch.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
  await touch.detach();
}

const browser = await chromium.launch();
let endListing = async () => {};
try {
  // 1. The header, for a visitor.
  const context = await browser.newContext(PHONE);
  const page = await context.newPage();
  watch(page, 'visitor');
  const call = caller(page);
  const asked = [];
  page.on('request', (request) => { if (request.resourceType() === 'image') asked.push(request.url()); });
  expect((await page.goto(`${BASE}/en`)).status() === 200, 'the home page');
  const header = page.getByRole('banner');
  const lines = header.getByRole('button', { name: 'Menu' });
  const beside = await lines.evaluate((button) => [...button.querySelectorAll('*')].filter((el) => el.children.length === 0 && el.textContent.trim() && el.getBoundingClientRect().width > 1).map((el) => el.textContent.trim()));
  expect(beside.length === 0 && !(await lines.evaluate((button) => button.innerText.trim() && button.getBoundingClientRect().width > 60)), `the three lines have words beside them: ${beside.join(', ')}`);
  const box = await header.getByRole('search').getByLabel('Search products').boundingBox();
  const form = await header.getByRole('search').boundingBox();
  expect(box.height >= 48 && form.width >= 320, `the search box is small: ${Math.round(form.width)} x ${Math.round(box.height)} px`);
  const you = header.getByRole('navigation', { name: 'You and your cart' });
  for (const [name, path] of [['Sign in', '/en/account'], ['Cart', '/en/cart']]) {
    const link = you.getByRole('link', { name, exact: true });
    const size = await link.boundingBox();
    expect(size.width >= 48 && size.height >= 48, `"${name}" in the header is ${Math.round(size.width)} x ${Math.round(size.height)} px`);
    expect((await link.locator('svg').count()) === 1 && new URL(await link.getAttribute('href'), BASE).pathname === path, `"${name}" in the header is no icon that opens ${path}`);
  }
  expect((await header.locator('[data-cart-count]').count()) === 0, 'an empty cart has a number');
  console.log(`1 the header: three lines without a word, a search box ${Math.round(form.width)} x ${Math.round(box.height)} px, the account and the cart as icons`);

  // 2. The home page: products first.
  const main = page.getByRole('main');
  const headings = await main.getByRole('heading', { level: 2 }).allInnerTexts();
  expect(JSON.stringify(headings) === JSON.stringify(['Categories', 'Popular products', 'Newly added', 'Best prices', 'Buy with confidence']), `the home page's parts: ${headings.join(', ')}`);
  const banner = await main.getByRole('heading', { level: 1 }).boundingBox();
  const shelf = (id) => main.locator(`section[aria-labelledby=${id}]`);
  const [categoriesAt, popularAt] = [await shelf('categories').boundingBox(), await shelf('popular').boundingBox()];
  expect(banner.y < categoriesAt.y && categoriesAt.y < popularAt.y && popularAt.y < 620, `the first products start at ${Math.round(popularAt.y)}px, below a screen of words`);
  // Those with something to order come first (D-169).
  const tree = (await call('GET', '/api/v1/catalog/categories?lang=en&goods_first=true')).body;
  const pictured = await shelf('categories').locator('li').evaluateAll((items) => items.map((item) => [item.innerText.trim().replace(/\s+/g, ' '), item.querySelectorAll('svg *').length]));
  expect(JSON.stringify(pictured.map(([name]) => name)) === JSON.stringify(tree.map((c) => c.name)), `the categories: ${JSON.stringify(pictured)}`);
  expect(pictured.every(([, shapes]) => shapes > 1), `a category without a picture: ${JSON.stringify(pictured)}`);
  const shelves = (await call('GET', '/api/v1/search/shelves?lang=en&once=true')).body;
  await page.waitForLoadState('networkidle');
  const photosAsked = () => new Set(asked.filter((url) => url.startsWith('http')).map((url) => new URL(url).pathname));
  const early = photosAsked();
  const groups = [['popular', 'popular', shelves.popular], ['newest', 'newly added', shelves.newest], ['best-prices', 'best prices', shelves.best_prices]];
  const drawn = new Map();
  for (const [id] of groups) drawn.set(id, await readCards(shelf(id)));
  // One photo may stand in several groups: what counts is where it stands first.
  const near = new Set([...drawn.values()].flat().filter((card) => card.photo?.below <= 1600).map((card) => card.photo.src));
  for (const [id, name, cards] of groups) {
    const shown = drawn.get(id);
    checkCards(shown, cards, shelves.on_cards, name);
    const wanted = cards.map((card) => card.slug).slice(0, shown.length);
    expect(JSON.stringify(shown.map((card) => card.slug)) === JSON.stringify(wanted), `${name}: ${shown.map((card) => card.slug).join(', ')} instead of ${wanted.join(', ')}`);
    expect(shown.length === Math.min(cards.length, id === 'newest' ? cards.length : 6), `${name}: ${shown.length} of ${cards.length} products on a phone`);
    for (const card of shown) {
      if (card.photo.below > 0) expect(card.photo.loading === 'lazy', `${name}: the photo of ${card.name}, ${Math.round(card.photo.below)}px below the screen, is fetched at once`);
      // Two screens down it has not been asked for at all.
      if (card.photo.below > 1600) expect(!early.has(card.photo.src) || near.has(card.photo.src), `${name}: the photo of ${card.name}, ${Math.round(card.photo.below)}px below the screen, was fetched before anybody scrolled`);
    }
  }
  expect(early.size > 0 && early.size <= 6, `${early.size} photos fetched before anybody scrolls`);
  // The row that is swiped: what comes from the side is fetched then.
  const row = shelf('newest').locator('ul');
  await row.scrollIntoViewIfNeeded();
  await page.waitForLoadState('networkidle');
  const last = row.locator('img').last();
  const before = photosAsked().size;
  await row.evaluate((list) => list.scrollTo({ left: list.scrollWidth }));
  await last.evaluate((img) => img.complete && img.naturalWidth > 0 ? null : new Promise((resolve, reject) => { img.addEventListener('load', resolve); setTimeout(() => reject(new Error('the last photo of the row does not come')), 10_000); }));
  const afterSwipe = photosAsked().size;
  await page.evaluate(() => window.scrollTo(0, 0));
  const fact = (card) => shelves.on_cards.find((row) => row.product_id === card.product_id);
  const cheapest = shelves.best_prices.map((card) => fact(card).price_santim);
  // While there are few goods each stands in one row (D-169), and a row may have a single one.
  const everywhere = groups.flatMap(([, , cards]) => cards.map((card) => card.slug));
  const isSmall = everywhere.length < 36;
  if (isSmall) expect(new Set(everywhere).size === everywhere.length, `a product stands in two rows: ${everywhere.join(', ')}`);
  expect(cheapest.length > (isSmall ? 0 : 1) && cheapest.every((price, i) => i === 0 || price >= cheapest[i - 1]), `the best prices are not the cheapest first: ${cheapest.join(', ')}`);
  expect(shelves.best_prices.every((card) => fact(card).price_is_fresh), 'a best price that its shop has not confirmed lately');
  await fits(page, 'the home page');
  await checkAccessibility(page, 'the home page (en)');
  await shot(page, 'home-en');
  console.log(`2 the home page: banner, ${tree.length} categories with pictures, then ${shelves.popular.length} popular, ${shelves.newest.length} newly added and ${shelves.best_prices.length} best-priced products; ${early.size} photos fetched at first, ${afterSwipe - before} more by swiping a row`);

  // 3. A category, from its picture; the filters; back to everything.
  await shelf('categories').getByRole('link', { name: tree[0].name }).tap();
  await page.waitForURL(`${BASE}/en/c/${tree[0].slug}`);
  await main.getByRole('heading', { level: 1, name: tree[0].name }).waitFor();
  // As the page asks: 24 to a page.
  const all = (await call('GET', `/api/v1/search?lang=en&category=${tree[0].slug}&limit=24`)).body;
  expect(all.total > 1, `the demo shop's ${tree[0].name} has ${all.total} products`);
  await main.getByText(`${all.total} products`, { exact: true }).waitFor();
  const grid = await readCards(main);
  checkCards(grid, all.results, all.on_cards, tree[0].name);
  expect(grid[0].y === grid[1].y && grid[1].x > grid[0].x + grid[0].width && grid[1].x + grid[1].width <= 360 && grid[0].width >= 150, `not two cards across: ${JSON.stringify(grid.slice(0, 3).map(({ x, y, width }) => ({ x, y, width })))}`);
  expect(!(await panel(page).isVisible()), 'the filters are open before anyone asks');
  await openPanel(page);
  const sheet = await panel(page).locator('.sheet-box').boundingBox();
  expect(sheet.x === 0 && sheet.width === 360 && Math.round(sheet.y + sheet.height) === 800 && sheet.y > 60, `the panel does not stand at the bottom of the screen: ${JSON.stringify(sheet)}`);
  await checkAccessibility(page, 'a category with the filters open (en)');
  await shot(page, 'filters-en');
  await panel(page).getByRole('button', { name: 'Close' }).tap();
  await panel(page).waitFor({ state: 'hidden' });
  // Above the panel, on the dimmed page, just where the cart is: the tap
  // closes the panel and does not open the cart.
  await openPanel(page);
  const cartAt = await you.getByRole('link', { name: 'Cart', exact: true }).boundingBox();
  const here = page.url();
  await page.touchscreen.tap(cartAt.x + cartAt.width / 2, cartAt.y + cartAt.height / 2);
  await panel(page).waitFor({ state: 'hidden' });
  await page.waitForTimeout(500);
  expect(page.url() === here && !(await page.evaluate(() => 'opening' in document.documentElement.dataset)), `a tap beside the panel went on to ${page.url()}`);
  // A price just above the cheapest, and the cheapest first.
  const cheapestHere = Math.min(...all.results.map((card) => card.min_price_santim).filter(Boolean));
  const limit = Math.ceil(cheapestHere / 100) + 1;
  await openPanel(page);
  await panel(page).getByText('Lowest price', { exact: true }).tap();
  await panel(page).getByLabel('Highest price (birr)').fill(String(limit));
  await panel(page).getByRole('button', { name: 'Show products' }).tap();
  await page.waitForURL((url) => url.searchParams.get('max') === String(limit) && url.searchParams.get('sort') === 'price');
  const { total: few } = (await call('GET', `/api/v1/search?lang=en&category=${tree[0].slug}&max_price=${limit * 100}`)).body;
  expect(few > 0 && few < all.total, `the filter keeps ${few} of ${all.total} products`);
  await main.getByText(few === 1 ? '1 product' : `${few} products`, { exact: true }).waitFor();
  const kept = await readCards(main);
  expect(kept.length === Math.min(few, 24) && kept.every((card) => Number(card.price.replace(/[^\d]/g, '')) <= limit), `up to ETB ${limit}, ${few} products: ${kept.map((card) => card.price).join(', ')}`);
  await main.getByRole('button', { name: /Filter and sort\s*2 on/ }).waitFor();
  // The panel marks what its page was asked for, whichever way leads there.
  const marked = () => panel(page).locator('form').evaluate((form_) => Object.fromEntries([...new FormData(form_)].filter(([, value]) => value && value !== 'relevance')));
  const marks = async (wanted, when) => {
    await page.waitForFunction((max) => document.querySelector('#filters input[name=max]').value === max, wanted.max ?? '', { timeout: 5_000 }).catch(() => {});
    expect(JSON.stringify(await marked()) === JSON.stringify(wanted), `${when} the panel has ${JSON.stringify(await marked())} marked instead of ${JSON.stringify(wanted)}`);
  };
  const chosen = { sort: 'price', max: String(limit) };
  await marks(chosen, 'after "Show products"');
  await page.goBack();
  await page.waitForURL(`${BASE}/en/c/${tree[0].slug}`);
  await marks({}, '"back" to all products:');
  await page.goForward();
  await page.waitForURL((url) => url.searchParams.get('max') === String(limit));
  await marks(chosen, '"forward" to the choice:');
  await main.getByText(few === 1 ? '1 product' : `${few} products`, { exact: true }).waitFor();
  // Cleared in the panel: every product again, and no panel over them.
  await openPanel(page);
  await panel(page).getByRole('link', { name: 'Clear filters' }).tap();
  await page.waitForURL(`${BASE}/en/c/${tree[0].slug}`);
  await main.getByText(`${all.total} products`, { exact: true }).waitFor();
  expect(await panel(page).waitFor({ state: 'hidden', timeout: 3_000 }).then(() => true, () => false), 'the panel stays open over the products after "Clear filters"');
  await marks({}, 'after "Clear filters"');
  await page.goBack();
  await page.waitForURL((url) => url.searchParams.get('max') === String(limit));
  await main.getByText(few === 1 ? '1 product' : `${few} products`, { exact: true }).waitFor();
  await main.getByRole('link', { name: /^Remove: Up to ETB/ }).tap();
  await page.waitForURL((url) => !url.searchParams.has('max') && url.searchParams.get('sort') === 'price');
  await main.getByText(`${all.total} products`, { exact: true }).waitFor();
  // What nobody can order now has no price and stands last.
  const sorted = (await readCards(main)).map((card) => Number(card.price.replace(/[^\d]/g, '')) || Infinity);
  expect(sorted.every((price, i) => i === 0 || price >= sorted[i - 1]), `not the cheapest first: ${sorted.join(', ')}`);
  await main.getByRole('link', { name: 'Remove: Lowest price' }).tap();
  await page.waitForURL(`${BASE}/en/c/${tree[0].slug}`);
  // What was taken away is no longer marked in the panel, and "back" marks it again.
  await marks({}, 'after taking the choices away');
  await page.goBack();
  await page.waitForURL((url) => url.searchParams.get('sort') === 'price');
  await page.waitForFunction(() => document.querySelector('#filters input[name=sort]:checked')?.value === 'price');
  await page.goForward();
  await page.waitForURL(`${BASE}/en/c/${tree[0].slug}`);
  await page.waitForFunction(() => document.querySelector('#filters input[name=sort]:checked')?.value === 'relevance');
  await fits(page, 'the category');
  await checkAccessibility(page, 'a category (en)');
  console.log(`3 ${tree[0].name}: ${all.total} products, two cards across; the panel slides up, closes with its button and with a tap beside it that goes nowhere else; "up to ETB ${limit}" leaves ${few}, and goes away with one tap`);

  // 4. Nothing found, an empty cart, and what is not there at all.
  await page.goto(`${BASE}/en/search?q=zzqxjvw`);
  await main.getByText('Nothing found for “zzqxjvw”.').waitFor();
  expect((await main.locator('svg').count()) > 0, 'nothing found: no drawing');
  await main.getByRole('heading', { name: "Can't find it? Ask for it" }).waitFor();
  await main.getByRole('link', { name: 'All categories' }).waitFor();
  const words = header.getByRole('search').getByLabel('Search products');
  expect((await words.inputValue()) === 'zzqxjvw', `the search box has forgotten the words: "${await words.inputValue()}"`);
  await checkAccessibility(page, 'nothing found (en)');
  await shot(page, 'nothing-found-en');
  await page.goto(`${BASE}/en/cart`);
  await main.getByText('Your cart is empty.').waitFor();
  expect((await main.locator('svg').count()) > 0, 'the empty cart: no drawing');
  await checkAccessibility(page, 'an empty cart (en)');
  await shot(page, 'empty-cart-en');
  await main.getByRole('link', { name: 'Find products' }).tap();
  await page.waitForURL(`${BASE}/en`);
  for (const [lang, title, home] of [['en', 'We could not find that page.', 'Go to the home page'], ['am', 'ያንን ገጽ ማግኘት አልቻልንም።', 'ወደ መነሻ ገጽ ይሂዱ']]) {
    for (const gone of [`/${lang}/p/no-such-product-for-this-journey`, `/${lang}/no-such-page`]) {
      expect((await page.goto(BASE + gone)).status() === 404, `${gone} does not answer "not found"`);
      expect((await main.getByRole('heading', { level: 1 }).innerText()) === title, `${gone}: ${await main.innerText()}`);
      expect((await main.locator('svg:visible').count()) > 0 && (await header.getByRole('search').isVisible()), `${gone}: no drawing or no search`);
      await fits(page, gone);
    }
    await checkAccessibility(page, `a page that is not there (${lang})`);
    await main.getByRole('link', { name: home }).tap();
    await page.waitForURL(`${BASE}/${lang}`);
  }
  // Words that were searched, mended in the box; on the next page it is empty.
  await page.goto(`${BASE}/en/search?q=zzqxjvw`);
  await words.fill('phone');
  await page.keyboard.press('Enter');
  await page.waitForURL(`${BASE}/en/search?q=phone`);
  await main.getByRole('heading', { level: 1, name: /“phone”/ }).waitFor();
  expect((await words.inputValue()) === 'phone' && !(await words.evaluate((el) => el === document.activeElement)), 'the words are gone, or the keyboard still covers the answer');
  // Who types again before the page is there keeps what they type.
  let arrives;
  const waiting = new Promise((resolve) => { arrives = resolve; });
  await page.route((url) => url.searchParams.has('_rsc') && url.searchParams.get('q') === 'tecno', async (route) => { await waiting; await route.continue(); });
  await words.fill('tecno');
  await page.keyboard.press('Enter');
  await words.tap();
  const askedFor = (request) => (request.url().includes('/search/suggest') ? new URL(request.url()).searchParams.get('q') : null);
  // The pause before suggestions are asked for ends a quarter of a second after
  // the last letter. Those for these words are waited for, so that they never
  // come up while the journey listens for the next ones (D-132).
  const forTheseWords = page.waitForRequest((request) => askedFor(request) === 'tecno spark', { timeout: 10_000 });
  await words.fill('tecno spark');
  arrives();
  await page.waitForURL(`${BASE}/en/search?q=tecno`);
  await main.getByRole('heading', { level: 1, name: /“tecno”/ }).waitFor();
  expect((await words.inputValue()) === 'tecno spark', `the page that arrived has put "${await words.inputValue()}" in the place of what was being typed`);
  await forTheseWords;
  await page.unrouteAll({ behavior: 'ignoreErrors' });
  // Products are suggested from two letters on.
  const suggested = [];
  const listen = (request) => { if (askedFor(request) !== null) suggested.push(askedFor(request)); };
  page.on('request', listen);
  await words.fill('t');
  await page.waitForTimeout(600);
  await words.fill('te');
  await page.locator('#q-suggestions a').first().waitFor();
  page.off('request', listen);
  expect(suggested.join() === 'te', `suggestions were asked for "${suggested.join()}" instead of "te"`);
  await page.keyboard.press('Escape');
  await page.locator('.bottom-bar a').first().tap();
  await page.waitForURL(`${BASE}/en`);
  await page.waitForFunction(() => document.querySelector('header input[type=search]').value === '');
  for (const path of ['/en/search?stock=1', `/en/c/${tree[0].slug}?sort=price`]) {
    await page.goto(`${BASE}${path}&page=99`);
    const at = new URL(page.url());
    expect(Number(at.searchParams.get('page') ?? 1) < 99 && `${at.pathname}${at.search}`.startsWith(path), `page 99 of ${path} leads to ${page.url()}`);
    expect((await readCards(main)).length > 0, `page 99 of ${path} shows no products`);
  }
  await page.goto(`${BASE}/en/c/${tree[0].slug}?q=zzqxjvw`);
  expect((await readCards(main)).length > 0, 'a category goes by the words of an earlier search');
  await page.goto(`${BASE}/en`);
  console.log('4 nothing found, an empty cart, a product that is gone and an address that never was: a drawing, words and a way on; the search box keeps the words, also of who is typing again, and suggests from two letters on; a page past the last is the last');

  // 5. A product with three photos, of the journey's own.
  const shopContext = await browser.newContext({ viewport: PHONE.viewport });
  const shop = await shopContext.newPage();
  watch(shop, 'shop');
  const asShop = await signInByCode(shop, SHOP);
  const sellerId = (await asShop('GET', '/api/v1/me')).body.sellers?.find((m) => m.store_slug === 'merkato-mobile')?.seller_id;
  expect(sellerId, 'the demo shop Merkato Mobile');
  await shop.goto(`${BASE}/en/seller/${sellerId}/listings/new`);
  // Three photos that differ, drawn here.
  const photos = await shop.evaluate(() => ['#0b4f3a', '#11694e', '#8fc4ae'].map((colour, index) => {
    const canvas = Object.assign(document.createElement('canvas'), { width: 800, height: 800 });
    const pen = canvas.getContext('2d');
    pen.fillStyle = '#ffffff';
    pen.fillRect(0, 0, 800, 800);
    pen.fillStyle = colour;
    pen.fillRect(150 + index * 40, 150, 420, 500);
    return canvas.toDataURL('image/png').split(',')[1];
  }));
  await shop.setInputFiles('input[name=photos]', photos.map((photo, i) => ({ name: `photo-${i + 1}.png`, mimeType: 'image/png', buffer: Buffer.from(photo, 'base64') })));
  await shop.getByLabel('Title', { exact: true }).fill(TITLE);
  await shop.locator('select[name=category_id]').selectOption({ label: 'Handmade and crafts' });
  await shop.getByLabel('Handmade', { exact: true }).check();
  await shop.getByLabel('Description', { exact: true }).fill('Three photos, listed by the browsing journey (DEMO).');
  await shop.getByLabel('Price in birr').fill('640');
  await shop.getByLabel('How many do you have?').fill('5');
  await shop.getByLabel('My own rider delivers it').check();
  await shop.getByLabel('I have read the list of things never sold on MarkX, and this item is not one of them.').check();
  await shop.getByRole('button', { name: 'Publish listing' }).click();
  await shop.getByText('Your listing is live.').or(shop.locator('main [role=alert]')).first().waitFor({ timeout: 30_000 });
  const productId = shop.url().match(/\/listings\/([0-9a-f-]{36})\?created=1$/)?.[1];
  expect(productId, `the journey's item was not listed: ${await shop.locator('main').innerText()}`);
  endListing = async () => {
    const ended = await asShop('POST', `/api/v1/seller/${sellerId}/listings/${productId}/end`);
    expect(ended.status < 300, `ending the journey's item: ${ended.status} ${JSON.stringify(ended.body)}`);
  };
  const worker = spawnSync('uv', ['run', 'python', '-m', 'markx.worker', '--once'], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(worker.status === 0, `the worker pass failed: ${`${worker.stdout}${worker.stderr}`.slice(-600)}`);
  const slug = (await asShop('GET', `/api/v1/seller/${sellerId}/listings/${productId}?lang=en`)).body.slug;

  asked.length = 0;
  await page.goto(`${BASE}/en/p/${slug}`);
  const gallery = main.locator('section[aria-label=Pictures]');
  await gallery.getByText('1 of 3', { exact: true }).waitFor();
  await page.waitForLoadState('networkidle');
  const own = () => new Set(asked.filter((url) => /\/(media|catalog)\//.test(url) || url.includes('.webp')));
  expect(own().size === 1, `${own().size} photos fetched before anyone touches them: ${[...own()].join(', ')}`);
  expect(await gallery.locator('img').first().evaluate((img) => img.complete && img.naturalWidth > 0), 'the first photo is not there');
  // The price and "Add to cart" stand at the bottom of the screen from the start.
  const add = main.getByRole('button', { name: 'Add to cart' });
  expect((await add.count()) === 1, `${await add.count()} "Add to cart" buttons for one offer`);
  expect((await main.locator('section[aria-labelledby=offers]').count()) === 0, 'the only offer stands on the page a second time');
  const bar = main.locator('.buy-bar');
  const atBottom = async (label) => {
    const at = await bar.boundingBox();
    expect(at.x === 0 && at.width === 360 && Math.round(at.y + at.height) === 800, `${label}: the bar is not at the bottom of the screen: ${JSON.stringify(at)}`);
  };
  await atBottom('the product page');
  expect((await bar.innerText()).includes('ETB 640'), `the bar does not say the price: ${await bar.innerText()}`);
  expect(!(await page.locator('.bottom-bar').isVisible()), 'the bottom bar stands under the "Add to cart" bar');
  await checkAccessibility(page, 'a product with three photos (en)');
  await shot(page, 'product-en');
  await swipeLeft(page, gallery.locator('ul').first());
  await gallery.getByText('2 of 3', { exact: true }).waitFor();
  await page.waitForFunction(() => [...document.querySelectorAll('section[aria-label=Pictures] ul:first-of-type img')].filter((img) => img.complete && img.naturalWidth > 0).length === 3);
  expect(own().size === 3, `${own().size} of three photos after a swipe`);
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
  await atBottom('the end of the product page');
  // Without a connection: what is wrong, and both ways on side by side.
  cutOff = true;
  await page.route('**/api/v1/cart/items/**', (route) => route.abort('connectionfailed'));
  await add.tap();
  await bar.getByRole('alert').waitFor();
  await atBottom('after a failure');
  const failed = await bar.boundingBox();
  expect(failed.height <= 130, `with an error the bar takes ${Math.round(failed.height)}px of the screen`);
  await shot(page, 'no-connection-en');
  await page.unroute('**/api/v1/cart/items/**');
  cutOff = false;
  await bar.getByRole('button', { name: 'Try again' }).tap();
  await bar.getByText('Added to your cart').waitFor();
  await cartSays(page, '1', 'after adding');
  await you.getByRole('link', { name: /^Cart\s+1 item$/ }).waitFor();
  await atBottom('after adding');
  await shot(page, 'added-en');
  await page.goto(`${BASE}/en`);
  await cartSays(page, '1', 'on the next page');
  await page.goto(`${BASE}/en/cart`);
  await main.locator('section select').first().selectOption('3');
  await cartSays(page, '3', 'after changing how many');
  await page.goto(`${BASE}/en/p/${slug}`);
  await bar.getByRole('button', { name: 'Add to cart' }).tap();
  await bar.getByText('Added to your cart').waitFor();
  await cartSays(page, '3', 'after "Add to cart" once more');
  // What the API does not take: why, where that helps.
  cutOff = true;
  for (const [lang, code, why] of [['en', 'cart_full', 'Your cart is full.'], ['en', 'cart_mixes_digital', 'Digital items are ordered on their own'], ['am', 'cart_full', 'ጋሪዎ ሞልቷል']]) {
    await page.goto(`${BASE}/${lang}/p/${slug}`);
    await page.route('**/api/v1/cart/items/**', (route) => route.fulfill({ status: 409, contentType: 'application/json', body: JSON.stringify({ error: { code, message: '' } }) }));
    await bar.locator('button[type=submit]').tap();
    const said = await bar.getByRole('alert').innerText();
    expect(said.includes(why), `${code} (${lang}): the bar says "${said}"`);
    await atBottom(`after ${code}`);
    await page.unroute('**/api/v1/cart/items/**');
  }
  cutOff = false;
  await page.goto(`${BASE}/en/cart`);
  await main.getByRole('button', { name: 'Remove' }).tap();
  await main.getByText('Your cart is empty.').waitFor();
  await cartSays(page, null, 'after removing it');
  // Several shops: the link to their offers stops where one can read them.
  let several = null;
  let versions = null;
  for (const card of all.results) {
    const { variants } = (await call('GET', `/api/v1/catalog/products/${card.slug}?lang=en`)).body;
    const { offers } = (await call('GET', `/api/v1/catalog/products/${card.slug}/offers?variant_id=${variants.find((v) => v.is_active).id}`)).body;
    if (offers.length > 1) several ??= card.slug;
    const everyOffer = (await call('GET', `/api/v1/catalog/products/${card.slug}/offers`)).body.offers;
    const sold = variants.filter((v) => everyOffer.some((offer) => offer.in_stock && offer.variant_id === v.id));
    if (sold.length > 1) versions ??= { slug: card.slug, first: sold[0], second: sold[1] };
  }
  expect(several, 'no demo product that two shops sell in the version its page opens with');
  await page.goto(`${BASE}/en/p/${several}`);
  await main.locator('a[href="#offers"]').tap();
  await page.waitForFunction(() => window.scrollY > 100);
  await page.waitForTimeout(300);
  const offersAt = await main.locator('h2#offers').boundingBox();
  const headerAt = await header.boundingBox();
  expect(offersAt.y >= headerAt.y + headerAt.height && offersAt.y < 400, `the link to the offers leads to ${Math.round(offersAt.y)}px, the header ends at ${Math.round(headerAt.y + headerAt.height)}px`);
  // One version goes into the cart, then another is looked at: the bar offers
  // that one, and does not say that it is in the cart already.
  expect(versions, 'no demo product that is sold in two versions');
  await page.goto(`${BASE}/en/p/${versions.slug}`);
  const version = main.locator('section[aria-labelledby=variant] a[aria-current=true]');
  const [opened] = await version.allInnerTexts();
  expect(opened === versions.first.label, `${versions.slug} opens with ${opened} instead of ${versions.first.label}, the first version one can order`);
  await bar.getByRole('button', { name: 'Add to cart' }).tap();
  await bar.getByText('Added to your cart').waitFor();
  await cartSays(page, '1', 'after adding the first version');
  await main.locator('section[aria-labelledby=variant]').getByRole('link', { name: versions.second.label, exact: true }).tap();
  await page.waitForURL((url) => url.searchParams.get('variant') === versions.second.id);
  await version.filter({ hasText: versions.second.label }).waitFor();
  expect((await bar.getByRole('button', { name: 'Add to cart' }).count()) === 1 && (await bar.getByRole('status').count()) === 0, `looking at ${versions.second.label}, the bar says: ${await bar.innerText()}`);
  await bar.getByRole('button', { name: 'Add to cart' }).tap();
  await bar.getByText('Added to your cart').waitFor();
  await cartSays(page, '2', 'after adding the second version too');
  for (const item of (await call('GET', '/api/v1/cart?lang=en')).body.groups.flatMap((group) => group.items)) await call('DELETE', `/api/v1/cart/items/${item.offer_id}`);
  // A shop's own page: a card for each version it offers, at its own price.
  const { store_slug: seller } = (await call('GET', `/api/v1/catalog/products/${several}/offers`)).body.offers[0];
  const offered = (await call('GET', `/api/v1/catalog/stores/${seller}/offers?lang=en`)).body;
  await page.goto(`${BASE}/en/s/${seller}`);
  const cards = await readCards(main.locator('section[aria-labelledby=offers]'));
  expect(cards.length === offered.length && cards.length > 1, `${seller} has ${offered.length} offers and shows ${cards.length}`);
  for (const [i, offer] of offered.entries()) {
    const card = cards[i];
    const price = offer.in_stock ? `ETB ${(offer.price_santim / 100).toLocaleString('en')}` : '';
    expect(card.name === offer.product_name && card.price === price && card.version === offer.variant_id && card.text.includes(offer.variant_label), `${seller}: ${offer.product_name}, ${offer.variant_label}, ${price}: ${JSON.stringify(card)}`);
    expect(!offer.rating_average || card.text.includes(offer.rating_average.toFixed(1)), `${seller}: ${card.name} does not show its rating: ${card.text}`);
    expect(card.text.includes('Price not confirmed lately') === Boolean(price && !offer.price_is_fresh), `${seller}: how old the price of ${card.name} is: ${card.text}`);
  }
  const twice = offered.find((offer) => offer.in_stock && offered.some((other_) => other_.product_slug === offer.product_slug && other_.id !== offer.id && other_.variant_id !== offer.variant_id));
  if (twice) {
    await main.locator(`a[href$="variant=${twice.variant_id}"]`).first().tap();
    await page.waitForURL((url) => url.searchParams.get('variant') === twice.variant_id);
    await main.locator('a[aria-current=true]', { hasText: twice.variant_label }).waitFor();
  }
  await page.goto(`${BASE}/en/p/${several}?zone=no_such_area`);
  await main.getByRole('button', { name: 'Add to cart' }).first().waitFor();
  expect((await main.locator('select[name=zone]').inputValue()) === '', 'an area nobody delivers to is still chosen');
  // The area, chosen: the total comes where one is looking.
  await main.locator('select[name=zone]').scrollIntoViewIfNeeded();
  const looking = await page.evaluate(() => Math.round(window.scrollY));
  await main.locator('select[name=zone]').selectOption({ index: 1 });
  await main.getByRole('button', { name: 'Show totals' }).tap();
  await page.waitForURL((url) => Boolean(url.searchParams.get('zone')) && url.searchParams.get('zone') !== 'no_such_area');
  await main.getByText(/to your door|Not delivered|delivered to|Delivered to/i).first().waitFor();
  const stood = await page.evaluate(() => Math.round(window.scrollY));
  expect(looking > 0 && Math.abs(stood - looking) < 60, `choosing an area moved the page from ${looking}px to ${stood}px`);
  console.log('5 a product with three photos: one fetched, a swipe brings the others; price and "Add to cart" stay at the bottom; the cart\'s number goes to 1, 3 and away; the link to the offers stops below the header; a shop\'s own page draws the same cards, each opening its version');

  // 6. Whose number it is.
  const buyerContext = await browser.newContext(PHONE);
  const [tab, other] = [await buyerContext.newPage(), await buyerContext.newPage()];
  watch(tab, 'buyer');
  watch(other, 'second tab');
  const buyerPhone = `09${randomInt(10000000, 100000000)}`;
  await tab.goto(`${BASE}/en/p/${slug}`);
  await other.goto(`${BASE}/en/help`);
  await tab.locator('.buy-bar button[type=submit]').tap();
  await cartSays(tab, '1', 'a visitor adds an item');
  await cartSays(other, '1', 'the second tab, after the first added an item');
  await signInOnThePage(tab, buyerPhone);
  await cartSays(tab, '1', 'after signing in, with the item brought along');
  await tab.goto(`${BASE}/en/cart`);
  await tab.locator('main section select').first().selectOption('2');
  await cartSays(tab, '2', 'the signed-in buyer takes two');
  await cartSays(other, '2', 'the second tab, after that');
  await tab.locator('header button[aria-controls=side-menu]').tap();
  await tab.locator('#side-menu').getByRole('button', { name: 'Sign out' }).tap();
  await tab.waitForURL(`${BASE}/en`);
  await cartSays(tab, null, 'after signing out');
  await cartSays(other, null, 'the second tab, after signing out in the first');
  await tab.locator('.bottom-bar a').nth(1).tap();
  await tab.waitForURL(`${BASE}/en/categories`);
  await cartSays(tab, null, 'on the next page, signed out');
  await signInOnThePage(tab, buyerPhone);
  await cartSays(tab, '2', 'after signing in again');
  await cartSays(other, '2', 'the second tab, after signing in again in the first');
  await buyerContext.close();
  console.log('6 the cart\'s number: a buyer\'s own, gone when they sign out, there when they come back, and the same in a second tab');

  // 7. A slow connection: the next page's shape, then the page; or "Back".
  let release = () => {};
  const hold = async () => {
    const held = new Promise((resolve) => { release = resolve; });
    await page.route((url) => url.searchParams.has('_rsc'), async (route) => {
      await held;
      await route.continue().catch(() => {}); // the page no longer wants it
    });
  };
  const letGo = async () => {
    release();
    await page.unrouteAll({ behavior: 'ignoreErrors' });
  };
  const scrolled = () => page.evaluate(() => Math.round(window.scrollY));
  const shows = async (way, kind) => {
    await page.waitForFunction((shape) => document.documentElement.dataset.opening === shape, kind, { timeout: 5_000 }).catch(() => { throw new Error(`${way}: nothing shows that a page is on its way`); });
    await page.locator(`.opening [data-page=${kind}]`).waitFor({ state: 'visible' });
    expect((await page.locator('.opening [data-page]:visible').count()) === 1, `${way}: more than one shape at once`);
    expect((await page.getByRole('status').filter({ hasText: 'Opening the page…' }).count()) === 1, 'the placeholder says nothing to a screen reader');
    expect(await header.isVisible(), 'the header is gone while a page opens');
  };
  const gone = async (way) => {
    await page.waitForFunction(() => !('opening' in document.documentElement.dataset), null, { timeout: 5_000 }).catch(() => { throw new Error(`${way}: the placeholder stays`); });
    expect(!(await page.locator('.opening').isVisible()), `${way}: the placeholder stays`);
  };
  /** A tap, "Back" while its page is on the way, and then the page's answer.
   * Playwright brings what it taps "into view" first, as a browser does for
   * the keyboard: for what stands in the header that must move nothing. */
  const thoughtBetter = async (way, kind, tap) => {
    const [address, place] = [page.url(), await scrolled()];
    await hold();
    await tap();
    await shows(way, kind);
    await page.evaluate(() => window.history.back());
    await gone(`${way}, then "Back"`);
    await letGo();
    await page.waitForTimeout(600);
    expect(page.url() === address && Math.abs((await scrolled()) - place) <= 1, `${way}, then "Back": at ${page.url()}, ${await scrolled()}px instead of ${address}, ${place}px`);
  };
  const menu = async (name) => {
    await lines.tap();
    await page.locator('#side-menu').getByRole('link', { name, exact: true }).tap();
  };
  await page.goto(`${BASE}/en/search?stock=1`);
  await page.locator('.bottom-bar a').nth(1).tap(); // so that there is a page before the list
  await page.waitForURL(`${BASE}/en/categories`);
  await main.getByRole('link', { name: tree[0].name, exact: true }).tap();
  await page.waitForURL(`${BASE}/en/c/${tree[0].slug}`);
  const fourth = main.locator('li a[href*="/p/"]').nth(3);
  await fourth.scrollIntoViewIfNeeded();
  await page.evaluate(() => window.scrollBy(0, 120));
  expect((await scrolled()) > 100, 'the list is too short to scroll');
  await thoughtBetter('a card', 'product', () => fourth.tap());
  await thoughtBetter('the home page in the bottom bar', 'list', () => page.locator('.bottom-bar a').first().tap());
  await thoughtBetter('the cart in the bottom bar', 'rows', () => page.locator('.bottom-bar a').nth(2).tap());
  await thoughtBetter('the account in the header', 'rows', () => you.getByRole('link', { name: 'Sign in', exact: true }).tap());
  await thoughtBetter('help in the menu', 'rows', () => menu('Help'));
  await thoughtBetter('a category in the menu', 'results', () => menu(tree[1].name));
  await thoughtBetter('a search', 'results', async () => { await words.fill('phone'); await page.keyboard.press('Enter'); });
  await thoughtBetter('a suggestion', 'product', async () => { await words.fill('tecn'); await page.locator('#q-suggestions a').first().tap(); });
  const from = await scrolled();
  await openPanel(page); // its button stands above the products
  await panel(page).getByText('In stock only').tap();
  await thoughtBetter('the filters', 'results', () => panel(page).getByRole('button', { name: 'Show products' }).tap());
  expect(!(await panel(page).isVisible()), 'the panel stays open over the page that was asked for');
  await page.evaluate((y) => window.scrollTo(0, y), from);
  // The page that does come takes the tap's place: "Back" is the list again,
  // where one was, and once more the page before it.
  const [list, place] = [page.url(), await scrolled()];
  await hold();
  await fourth.tap();
  await shows('a card', 'product');
  await page.waitForTimeout(400);
  await shot(page, 'opening-product');
  await letGo();
  await page.waitForURL(/\/en\/p\//);
  await main.getByRole('heading', { level: 1 }).waitFor();
  await gone('a card, arrived');
  await page.goBack();
  await page.waitForURL(list);
  await page.waitForFunction((y) => Math.abs(window.scrollY - y) <= 2, place, { timeout: 5_000 }).catch(async () => { throw new Error(`"Back" from the product leads to ${await scrolled()}px of the list instead of ${place}px`); });
  await page.goBack();
  await page.waitForURL(`${BASE}/en/categories`);
  console.log('7 a slow page: its shape is shown in its place, whichever way leads there, and is gone when the page is there; "Back" in the meantime leaves everything as it was');

  // Amharic: the home page, a category with the panel open, the product.
  for (const [path, label] of [['/am', 'the home page (am)'], ['/am/search?q=zzqxjvw', 'nothing found (am)'], [`/am/p/${slug}`, 'a product with three photos (am)'], ['/am/cart', 'an empty cart (am)'], ['/am/categories', 'all categories (am)'], [`/am/c/${tree[0].slug}`, 'a category (am)']]) {
    await page.goto(`${BASE}${path}`);
    await fits(page, label);
    await checkAccessibility(page, label);
  }
  await openPanel(page, 'አጣራና ደርድር');
  await checkAccessibility(page, 'a category with the filters open (am)');
  await shot(page, 'filters-am');
  await context.close();

  // 8. No script at all (an old phone, or a page still loading).
  const plainContext = await browser.newContext({ ...PHONE, javaScriptEnabled: false });
  const plain = await plainContext.newPage();
  await plain.goto(`${BASE}/en/search?q=phone`);
  expect((await plain.locator('header input[type=search]').inputValue()) === 'phone', 'without script the search box has forgotten the words');
  await plain.locator('header input[type=search]').fill('samsung');
  await plain.locator('header form[role=search] button[type=submit]').tap();
  await plain.waitForURL(`${BASE}/en/search?q=samsung`);
  const button = plain.locator('button[popovertarget=filters]').filter({ hasText: 'Filter and sort' });
  await button.tap();
  await plain.locator('#filters').waitFor({ state: 'visible' });
  await plain.waitForTimeout(500); // it slides; Playwright cannot follow that where scripts are off
  await plain.locator('#filters label').filter({ hasText: 'In stock only' }).tap();
  await plain.locator('#filters button[type=submit]').tap();
  await plain.waitForURL(/[?&]stock=1/);
  await plain.goto(`${BASE}/en/p/${slug}`);
  const links = await plain.locator('section[aria-label=Pictures] li a').evaluateAll((all_) => all_.map((a) => a.getAttribute('href')));
  expect(links.length === 3 && new Set(links).size === 3, `without script ${links.length} photos can be reached`);
  for (const [address, words_] of [['/en/no-such-page', 'We could not find that page.'], ['/am/no-such-page?from=1', 'ያንን ገጽ ማግኘት አልቻልንም።']]) {
    expect((await plain.goto(BASE + address)).status() === 404 && (await plain.locator('h1:visible').allInnerTexts()).join() === words_, `without script ${address} says: ${await plain.locator('body').innerText()}`);
  }
  await plainContext.close();
  console.log('8 without any script: a search, the panel and its choices work, every photo has its link, and an address that never was says so');

  // 9. The narrowest phone, and a wide screen. The shop writes about itself,
  // so that its page shows what a shop has written; put back at the end. Its hours stand
  // there day by day since D-171.
  const about = 'Phones and what belongs to them, sold and repaired. Mon to Sat, 8:30 to 19:00.';
  const said = (await asShop('GET', `/api/v1/seller/${sellerId}/store`)).body.description;
  const writes = async (description) => {
    const saved = await asShop('PATCH', `/api/v1/seller/${sellerId}/store`, { description });
    expect(saved.status === 200, `what the shop writes: ${saved.status} ${JSON.stringify(saved.body)}`);
  };
  await writes(about);
  const endOnly = endListing;
  endListing = async () => {
    await endOnly();
    await writes(said);
  };
  const narrow = await (await browser.newContext({ viewport: { width: 320, height: 640 }, hasTouch: true, isMobile: true })).newPage();
  watch(narrow, 'narrow');
  for (const lang of ['en', 'am']) {
    for (const path of ['', '/search?q=phone', `/c/${tree[0].slug}`, `/p/${slug}`, '/categories', '/cart', '/s/merkato-mobile']) {
      await narrow.goto(`${BASE}/${lang}${path}`);
      await fits(narrow, `/${lang}${path} at 320 px`);
      if (path.startsWith('/s/')) {
        await narrow.getByText(about).waitFor();
        expect(await narrow.locator('main dt').count() === 7, `/${lang}${path}: its hours are missing`);
      }
      if (/^\/[ps]\//.test(path)) await fitsLongWords(narrow, `/${lang}${path} at 320 px`);
    }
  }
  const wide = await (await browser.newContext({ viewport: { width: 1280, height: 900 } })).newPage();
  watch(wide, 'wide');
  await wide.goto(`${BASE}/en/c/${tree[0].slug}`);
  const side = await wide.locator('#filters').boundingBox();
  const first = await wide.getByRole('main').locator('a[href*="/p/"]').first().boundingBox();
  expect(side.x + side.width <= first.x && side.y < 400, 'on a wide screen the filters do not stand beside the products');
  const showAt = async () => wide.locator('#filters button[type=submit]').boundingBox();
  expect((await showAt()).y + 48 <= 900, `on a wide screen "Show products" stands at ${Math.round((await showAt()).y)}px, below the window`);
  await wide.locator('#filters').getByText('Lowest price', { exact: true }).click();
  await wide.locator('#filters button[type=submit]').click();
  await wide.waitForURL((url) => url.searchParams.get('sort') === 'price');
  for (const words of ['Sign in', 'Cart']) {
    const size = await wide.getByRole('banner').getByText(words, { exact: true }).last().boundingBox();
    expect(size && size.width > 20, `on a wide screen the header does not say "${words}"`);
  }
  await checkAccessibility(wide, 'a category on a wide screen (en)');
  await fits(wide, 'a category at 1,280 px');
  await shot(wide, 'category-wide-en');
  // A tablet, turned while the panel is open; and a keyboard that goes back
  // to the page the panel covers.
  const isOpen = () => wide.locator('#filters').evaluate((el) => el.matches(':popover-open'));
  const show = wide.getByRole('main').getByRole('button', { name: 'Filter and sort' });
  await wide.setViewportSize({ width: 800, height: 1100 });
  await show.click();
  expect(await isOpen(), 'the panel does not open on an upright tablet');
  await wide.setViewportSize({ width: 1100, height: 800 });
  await wide.waitForFunction(() => !document.querySelector('#filters').matches(':popover-open'));
  expect(await wide.locator('#filters').isVisible(), 'the turned tablet has no filters');
  await wide.setViewportSize({ width: 800, height: 1100 });
  await show.focus();
  await wide.keyboard.press('Enter');
  expect(await isOpen(), 'the keyboard does not open the panel');
  await wide.locator('#filters').getByRole('button', { name: 'Close' }).focus();
  await wide.keyboard.press('Shift+Tab');
  await wide.waitForFunction(() => !document.querySelector('#filters').matches(':popover-open'));
  // The bar with "Add to cart" stays here too, where no bottom bar is.
  await wide.goto(`${BASE}/en/p/${slug}`);
  const under = await wide.evaluate(() => {
    window.scrollTo(0, document.documentElement.scrollHeight);
    const top = document.querySelector('.buy-bar').getBoundingClientRect().top;
    return [...document.querySelectorAll('footer a')].filter((link) => link.getBoundingClientRect().bottom > top).map((link) => link.textContent);
  });
  expect(under.length === 0, `on a tablet "Add to cart" lies on the last links of the page: ${under.join(', ')}`);
  console.log('9 nothing is wider than a 320-pixel phone; on a wide screen the filters stand beside the products with their button in view, and never stay open over a page that is turned or used by the keyboard');

  // 10. Large letters, a phone held sideways, the keyboard, a contrast theme.
  const everyPage = ['', '/search?zone=bole&q=phone', `/c/${tree[0].slug}`, `/p/${several}?zone=bole`, `/p/${slug}`, '/categories', '/cart', '/s/merkato-mobile'];
  const letters = async (page_, size) => (await page_.context().newCDPSession(page_)).send('Page.setFontSizes', { fontSizes: { standard: size, fixed: size } });
  const headerLeft = (page_) => page_.evaluate(() => {
    window.scrollTo(0, 700);
    const { bottom } = document.querySelector('header').getBoundingClientRect();
    return Math.max(0, Math.round(bottom)) / window.innerHeight;
  });
  const large = await (await browser.newContext(PHONE)).newPage();
  watch(large, 'large letters');
  await letters(large, 32);
  for (const lang of ['en', 'am']) {
    for (const path of everyPage) {
      await large.goto(`${BASE}/${lang}${path}`);
      await fits(large, `/${lang}${path} with letters twice as large`);
      await unsqueezed(large, `/${lang}${path} with letters twice as large`);
    }
  }
  await large.goto(`${BASE}/en/p/${several}`);
  expect((await headerLeft(large)) === 0, `with letters twice as large the header keeps ${Math.round((await headerLeft(large)) * 100)} % of the screen`);
  // "Add to cart" stands in its place on the page there, and the names in the
  // bottom bar go on in a second line instead of over each other.
  const bars = (page_) => page_.evaluate(() => {
    const names = [...document.querySelectorAll('.bottom-bar a')].map((link) => {
      const words = document.createRange();
      words.selectNodeContents(link.lastChild);
      const [at, of] = [words.getBoundingClientRect(), link.getBoundingClientRect()];
      return { name: link.textContent, over: Math.round(Math.max(at.right - of.right, of.left - at.left)), seen: of.height > 0 };
    });
    return { buy: getComputedStyle(document.querySelector('.buy-bar')).position, names };
  });
  for (const lang of ['en', 'am']) {
    await large.goto(`${BASE}/${lang}/p/${slug}`);
    const { buy, names } = await bars(large);
    expect(buy === 'static', `with letters twice as large "Add to cart" lies over the page (${buy})`);
    expect(names.length === 5 && names.every(({ over, seen }) => seen && over <= 0), `with letters twice as large the names in the bottom bar run into each other: ${JSON.stringify(names)}`);
  }
  const sideways = await (await browser.newContext({ ...PHONE, viewport: { width: 780, height: 360 } })).newPage();
  await sideways.goto(`${BASE}/en/p/${several}`);
  expect((await headerLeft(sideways)) === 0, `on a phone held sideways the header keeps ${Math.round((await headerLeft(sideways)) * 100)} % of the screen`);
  await sideways.goto(`${BASE}/en/p/${slug}`);
  expect((await sideways.locator('.buy-bar').evaluate((el) => getComputedStyle(el).position)) === 'static', 'on a phone held sideways "Add to cart" lies over the page');
  await wide.setViewportSize({ width: 1280, height: 720 });
  await wide.goto(`${BASE}/en/c/${tree[0].slug}`);
  await wide.locator('#filters input[name=sort]').first().focus();
  let stops = 0;
  for (const key of ['Tab', 'Shift+Tab']) {
    for (let i = 0; i < 20; i += 1) {
      const seen = await wide.evaluate(() => {
        const at = document.activeElement;
        if (!at.closest('#filters form')) return null;
        // A choice is drawn by its label; the buttons below stand over the rest.
        const box_ = (at.matches('.peer') ? at.parentElement : at).getBoundingClientRect();
        const top = document.querySelector('header').getBoundingClientRect().bottom;
        const foot = at.closest('form > div:last-child') ? window.innerHeight : document.querySelector('#filters button[type=submit]').parentElement.getBoundingClientRect().top;
        return { name: at.name || at.textContent, share: (Math.min(box_.bottom, foot) - Math.max(box_.top, top)) / box_.height };
      });
      if (!seen && i > 0) break; // past the end; the way back starts there
      if (seen) {
        stops += 1;
        expect(seen.share > 0.99, `by keyboard (${key}) only ${Math.round(seen.share * 100)} % of "${seen.name}" is seen`);
      }
      await wide.keyboard.press(key);
      await wide.waitForTimeout(30);
    }
  }
  expect(stops > 12, `the keyboard reaches ${stops} of the filters' controls`);
  const contrast = await (await browser.newContext({ ...PHONE, forcedColors: 'active' })).newPage();
  await contrast.goto(`${BASE}/en/c/${tree[0].slug}?sort=price`);
  const colours = await contrast.evaluate(() => {
    const of = (selector) => getComputedStyle(document.querySelector(selector));
    const chosen_ = '#filters input[name=sort]:checked + span';
    const other_ = '#filters input[name=sort]:not(:checked) + span';
    return { chosen: of(chosen_).backgroundColor, other: of(other_).backgroundColor, box: of('#q').borderTopWidth, frame: of('#q').borderTopColor, page: of('body').backgroundColor };
  });
  expect(colours.chosen !== colours.other, `in a contrast theme what is chosen looks like the rest: ${JSON.stringify(colours)}`);
  expect(colours.box === '1px' && colours.frame !== colours.page && colours.frame !== 'rgba(0, 0, 0, 0)', `in a contrast theme the search box has no frame: ${JSON.stringify(colours)}`);
  console.log(`10 letters twice as large and a phone held sideways: nothing is too wide, the header and "Add to cart" make room, and the names in the bottom bar stand apart; the keyboard sees all ${stops} stops of the filters; a contrast theme shows what is chosen`);
} finally {
  // The journey's own item is taken down whatever happened.
  await endListing().catch((error) => errors.push(String(error)));
  await browser.close();
}
expect(errors.length === 0, `console errors:\n${errors.join('\n')}`);
console.log('browsing journey: passed');
