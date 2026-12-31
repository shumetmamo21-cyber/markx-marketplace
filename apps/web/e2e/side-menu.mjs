// The header and the side menu (D-118), in a real browser on a 360-pixel
// phone with a touch screen, against a running API (8000) and web app (3000)
// filled by scripts/seed_demo.py (DEMO data):
//
//   node e2e/side-menu.mjs [screenshot-folder]
//
// 1. A visitor: the header is a dark green bar, the three-line menu button on
//    the left of MarkX's own mark in white. The button opens the side menu:
//    every category of the shop (as the API lists them), Your account, Your
//    orders, Cart, Become a seller, Language (English / አማርኛ), Help and Sign
//    in. axe finds nothing with the menu open. A tap outside the menu closes
//    it, the back gesture closes it and stays on the page, Escape closes it.
// 2. A category in the menu opens its products; back returns to the page.
// 3. Help opens from the menu.
// 4. አማርኛ in the menu shows the same page in Amharic and is remembered; the
//    menu, open in Amharic, passes axe too; English again from the menu.
// 5. A new demo phone, signed in: the menu offers Become a seller and Sign
//    out. Become a seller opens the seller application with no invitation
//    (the founder's decision, D-118), as do the account page and the
//    sign-in page ("Sell on MarkX"). Sign out from the menu.
// 6. A demo shop: the menu offers Your shop, which opens its dashboard.
//
// Each run signs one new demo phone and one demo shop in by code once. It
// sends no application, so it changes nothing another journey relies on.
import { randomInt } from 'node:crypto';
import { createRequire } from 'node:module';

import { checkAccessibility } from './a11y.mjs';
import { BRAND } from './name.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const BASE = process.env.MARKX_WEB_ORIGIN || 'http://localhost:3000';
const shots = process.argv[2];
const NEW_PHONE = `0915${Array.from({ length: 6 }, () => randomInt(10)).join('')}`;
const SHOP = '0911000901';
const PINE = 'rgb(11, 79, 58)';
const WHITE = 'rgb(255, 255, 255)';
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

async function signInByCode(page, phone) {
  await page.goto(`${BASE}/en/sign-in`);
  const call = caller(page);
  const asked = await call('POST', '/api/v1/auth/otp/request', { phone, language: 'en' });
  expect(asked.status === 200 || asked.status === 202, `code for ${phone}: ${asked.status} ${JSON.stringify(asked.body)}`);
  const inbox = (await call('GET', `/api/v1/dev/sms-inbox?phone=${phone}`)).body;
  const verified = await call('POST', '/api/v1/auth/otp/verify', { phone, code: inbox.at(-1).text.match(/\b\d{6}\b/)[0] });
  expect(verified.status === 200, `sign-in ${phone}: ${verified.status}`);
  return call;
}

const menu = (page) => page.locator('dialog#side-menu');
const isOpen = (page) => menu(page).evaluate((dialog) => dialog.open);

/** Taps the three lines and waits for the menu. */
async function openMenu(page, name = 'Menu') {
  const button = page.getByRole('banner').getByRole('button', { name });
  await button.tap();
  await menu(page).waitFor({ state: 'visible' });
  expect((await button.getAttribute('aria-expanded')) === 'true', 'the menu button does not say the menu is open');
}

/** Waits until the menu is closed, its button says so, and the menu's own
 * history entry is gone (taken back, or replaced by the next page). */
async function closed(page, how) {
  await page.waitForFunction(() => {
    const button = document.querySelector('header button[aria-controls=side-menu]');
    return !document.querySelector('dialog#side-menu').open && button.getAttribute('aria-expanded') === 'false' && !window.history.state?.markxMenu;
  }, null, { timeout: 10_000 }).catch(() => {
    throw new Error(`${how}: the menu did not close, or left its history entry behind`);
  });
}

async function fitsThePhone(page, label) {
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(wide <= 0, `${label}: ${wide}px wider than a 360px screen`);
}

/** The menu's items, by their names, as a person sees them. */
async function itemNames(page) {
  return menu(page).locator('a, button').evaluateAll((els) => els.filter((el) => el.getClientRects().length > 0).map((el) => el.textContent.trim()));
}

(async () => {
  const browser = await chromium.launch();
  const errors = [];
  const watch = (page, who) => page.on('console', (m) => {
    if (m.type() !== 'error' || /_rsc=|404 \(Not Found\)/.test(m.text())) return;
    errors.push(`${who}: ${m.text().slice(0, 140)}`);
  });

  // 1. A visitor, on the home page.
  const visitorContext = await browser.newContext(PHONE);
  const visitor = await visitorContext.newPage();
  watch(visitor, 'visitor');
  expect((await visitor.goto(`${BASE}/en`)).status() === 200, 'the home page');
  const header = visitor.getByRole('banner');
  expect((await header.evaluate((el) => getComputedStyle(el).backgroundColor)) === PINE, 'the header is not the dark green bar');
  const button = header.getByRole('button', { name: 'Menu' });
  const mark = header.getByRole('link', { name: /Mark\s?X/ });
  const [buttonBox, markBox] = [await button.boundingBox(), await mark.boundingBox()];
  expect(buttonBox.x < markBox.x && buttonBox.x < 40, `the menu button is not on the left (at ${buttonBox.x}px, the mark at ${markBox.x}px)`);
  expect((await button.locator('svg path').getAttribute('d')) === 'M4 7h16M4 12h16M4 17h16', 'the menu button is not three lines');
  const markColours = await mark.locator('svg path').evaluateAll((paths) => paths.map((p) => getComputedStyle(p).stroke));
  const markText = await mark.evaluate((el) => getComputedStyle(el.querySelector('span')).color);
  expect(markColours.every((c) => c === WHITE) && markText === WHITE, `the ${BRAND} mark is not white: ${markColours.join(', ')} / ${markText}`);
  await fitsThePhone(visitor, 'the home page');
  console.log(`1 the header: a dark green bar, the three-line button on the left of the white ${BRAND} mark`);

  await openMenu(visitor);
  const tree = (await caller(visitor)('GET', '/api/v1/catalog/categories?lang=en')).body;
  const flatten = (nodes) => nodes.filter((n) => n.is_active).flatMap((n) => [n, ...flatten(n.children)]);
  const categories = flatten(tree);
  expect(categories.length > 0, 'the demo shop has no categories');
  const shownCategories = await menu(visitor).locator('section[aria-labelledby=side-menu-categories] a').evaluateAll((links) => links.map((a) => [a.textContent.trim(), a.getAttribute('href')]));
  expect(JSON.stringify(shownCategories) === JSON.stringify(categories.map((c) => [c.name, `/en/c/${c.slug}`])), `the menu's categories ${JSON.stringify(shownCategories)} are not every category`);
  const visitorItems = await itemNames(visitor);
  for (const name of ['Close', 'Your account', 'Your orders', 'Cart', 'Become a seller', 'English', 'አማርኛ', 'Help', 'Sign in']) {
    expect(visitorItems.includes(name), `the visitor's menu has no "${name}": ${visitorItems.join(', ')}`);
  }
  expect(!visitorItems.includes('Sign out') && !visitorItems.includes('Your shop'), 'the visitor is offered Sign out or Your shop');
  await checkAccessibility(visitor, 'side menu open, a visitor (en)');
  await fitsThePhone(visitor, 'the menu open');
  if (shots) await visitor.screenshot({ path: `${shots}/side-menu-visitor-en.png` });
  expect((await visitor.evaluate(() => document.activeElement?.closest('dialog')?.id)) === 'side-menu', 'focus did not move into the open menu');
  console.log(`  the menu lists all ${categories.length} categories and every item, focus inside it; axe finds nothing`);

  // A tap outside the menu closes it, on the same page, with no extra step back.
  await visitor.touchscreen.tap(350, 400);
  await closed(visitor, 'a tap outside');
  expect(new URL(visitor.url()).pathname === '/en', `a tap outside left the page: ${visitor.url()}`);
  // The back gesture closes it and stays on the page.
  await openMenu(visitor);
  await visitor.goBack();
  await closed(visitor, 'the back gesture');
  expect(new URL(visitor.url()).pathname === '/en', `back left the page: ${visitor.url()}`);
  // Escape (a keyboard) and the close button close it too.
  await openMenu(visitor);
  await visitor.keyboard.press('Escape');
  await closed(visitor, 'Escape');
  await openMenu(visitor);
  await menu(visitor).getByRole('button', { name: 'Close' }).tap();
  await closed(visitor, 'the close button');
  expect(new URL(visitor.url()).pathname === '/en', `closing left the page: ${visitor.url()}`);
  console.log('  closed by a tap outside, the back gesture, Escape and the close button, staying on the page');

  // 2. A category opens its products; back returns to the home page.
  await openMenu(visitor);
  const phones = categories.find((c) => c.slug === 'phones') ?? categories[0];
  await menu(visitor).getByRole('link', { name: phones.name, exact: true }).tap();
  await visitor.waitForURL(`${BASE}/en/c/${phones.slug}`);
  await visitor.getByRole('heading', { level: 1, name: phones.name }).waitFor();
  const products = await visitor.locator('main a[href^="/en/p/"]').count();
  expect(products > 0, `${phones.name} shows no products`);
  expect(!(await isOpen(visitor)), 'the menu stayed open on the category page');
  await visitor.goBack();
  await visitor.waitForURL(`${BASE}/en`);
  console.log(`2 the menu's "${phones.name}" opened its ${products} product links; back returned home`);

  // 3. Help.
  await openMenu(visitor);
  await menu(visitor).getByRole('link', { name: 'Help', exact: true }).tap();
  await visitor.waitForURL(`${BASE}/en/help`);
  await visitor.getByRole('heading', { level: 1, name: 'Help' }).waitFor();
  await visitor.getByRole('heading', { name: `Contact ${BRAND}` }).waitFor();
  await checkAccessibility(visitor, 'help (en)');
  console.log('3 Help opened from the menu:', await visitor.locator('section[aria-labelledby=help-contact] p').innerText());

  // 4. Amharic from the menu: the same page, remembered; the menu in Amharic.
  await openMenu(visitor);
  await menu(visitor).getByRole('link', { name: 'አማርኛ' }).tap();
  await visitor.waitForURL(`${BASE}/am/help`);
  await visitor.getByRole('heading', { level: 1, name: 'እርዳታ' }).waitFor();
  expect((await visitor.locator('html').getAttribute('lang')) === 'am', 'the page is not in Amharic');
  const remembered = (await visitorContext.cookies()).find((c) => c.name === 'markx_lang')?.value;
  expect(remembered === 'am', `the language is not remembered: ${remembered}`);
  await openMenu(visitor, 'ምናሌ');
  const amharicItems = await itemNames(visitor);
  for (const name of ['ዝጋ', 'መለያዎ', 'ትዕዛዞችዎ', 'ቅርጫት', 'ሻጭ ይሁኑ', 'እርዳታ', 'ይግቡ']) {
    expect(amharicItems.includes(name), `the Amharic menu has no "${name}": ${amharicItems.join(', ')}`);
  }
  await checkAccessibility(visitor, 'side menu open, a visitor (am)');
  if (shots) await visitor.screenshot({ path: `${shots}/side-menu-visitor-am.png` });
  await menu(visitor).getByRole('link', { name: 'English' }).tap();
  await visitor.waitForURL(`${BASE}/en/help`);
  await closed(visitor, 'a language chosen');
  console.log('4 አማርኛ from the menu: the same page in Amharic, remembered; the Amharic menu passes axe; English again');

  // Sign in, from the menu: the sign-in page offers "Sell on MarkX".
  await openMenu(visitor);
  await menu(visitor).getByRole('link', { name: 'Sign in', exact: true }).tap();
  await visitor.waitForURL(`${BASE}/en/sign-in`);
  const sell = visitor.locator('section[aria-labelledby=sell]');
  await sell.getByRole('heading', { name: `Sell on ${BRAND}` }).waitFor();
  await sell.getByRole('link', { name: 'Become a seller' }).tap();
  await visitor.waitForURL(/\/en\/sign-in\?next=/);
  await sell.getByText(`Sign in to apply to sell on ${BRAND}.`).waitFor();
  console.log(`  a visitor: "Sell on ${BRAND}" on the sign-in page asks them to sign in first, then brings them to the application`);
  await visitorContext.close();

  // 5. A new demo phone, signed in.
  const buyerContext = await browser.newContext(PHONE);
  const buyer = await buyerContext.newPage();
  watch(buyer, 'new phone');
  const asBuyer = await signInByCode(buyer, NEW_PHONE);
  expect((await asBuyer('GET', '/api/v1/seller/eligibility')).body.may_apply === true, 'a new phone may not apply without an invitation');
  await buyer.goto(`${BASE}/en`);
  await openMenu(buyer);
  const buyerItems = await itemNames(buyer);
  for (const name of ['Your account', 'Your orders', 'Cart', 'Become a seller', 'Help', 'Sign out']) {
    expect(buyerItems.includes(name), `the signed-in menu has no "${name}": ${buyerItems.join(', ')}`);
  }
  expect(!buyerItems.includes('Sign in') && !buyerItems.includes('Your shop'), 'a signed-in buyer is offered Sign in or Your shop');
  await menu(buyer).getByText(`+251${NEW_PHONE.slice(1)}`).waitFor();
  await checkAccessibility(buyer, 'side menu open, signed in (en)');
  await menu(buyer).getByRole('link', { name: 'Become a seller' }).tap();
  await buyer.waitForURL(`${BASE}/en/seller`);
  await buyer.getByRole('heading', { level: 1, name: `Open a shop on ${BRAND}` }).waitFor();
  expect(!(await buyer.getByText('by invitation for now').count()), 'the application still asks for an invitation');
  console.log('5 a new phone, signed in: Become a seller in the menu opens the seller application, with no invitation');
  // The account page.
  await buyer.goto(`${BASE}/en/account`);
  const accountSell = buyer.locator('section[aria-labelledby=sell]');
  await accountSell.getByRole('heading', { name: `Sell on ${BRAND}` }).waitFor();
  await accountSell.getByRole('link', { name: 'Become a seller' }).tap();
  await buyer.waitForURL(`${BASE}/en/seller`);
  await buyer.getByRole('heading', { level: 1, name: `Open a shop on ${BRAND}` }).waitFor();
  // The sign-in page, signed in.
  await buyer.goto(`${BASE}/en/sign-in`);
  await buyer.locator('section[aria-labelledby=sell]').getByRole('link', { name: 'Become a seller' }).tap();
  await buyer.waitForURL(`${BASE}/en/seller`);
  await buyer.getByRole('heading', { level: 1, name: `Open a shop on ${BRAND}` }).waitFor();
  console.log(`  "Sell on ${BRAND}" on the account page and on the sign-in page opens the application too`);
  // Sign out from the menu.
  await buyer.goto(`${BASE}/en/cart`);
  await openMenu(buyer);
  await menu(buyer).getByRole('button', { name: 'Sign out' }).tap();
  await buyer.waitForURL(`${BASE}/en`);
  await openMenu(buyer);
  await menu(buyer).getByRole('link', { name: 'Sign in', exact: true }).waitFor();
  await buyer.goto(`${BASE}/en/account`);
  await buyer.waitForURL(/\/en\/sign-in\?next=/);
  console.log('  signed out from the menu: it offers Sign in again, and the account page asks to sign in');
  await buyerContext.close();

  // 6. A demo shop: Your shop.
  const shopContext = await browser.newContext(PHONE);
  const shop = await shopContext.newPage();
  watch(shop, 'shop');
  await signInByCode(shop, SHOP);
  await shop.goto(`${BASE}/en`);
  await openMenu(shop);
  const shopItems = await itemNames(shop);
  expect(shopItems.includes('Your shop') && !shopItems.includes('Become a seller'), `a shop's menu: ${shopItems.join(', ')}`);
  await menu(shop).getByRole('link', { name: 'Your shop' }).tap();
  await shop.waitForURL(/\/en\/seller\/[0-9a-f-]{36}/);
  console.log('6 a demo shop: Your shop in the menu opens its dashboard');
  await shopContext.close();

  await browser.close();
  expect(errors.length === 0, `console errors:\n${errors.join('\n')}`);
  console.log('side menu journey: passed');
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
