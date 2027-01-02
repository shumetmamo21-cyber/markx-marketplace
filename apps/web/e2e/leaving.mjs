// Deleting the own account, and the app beside the browser of the same phone (D-204), on a 360-pixel
// phone in a real browser against a running API (8000) and web app (3000) filled by
// scripts/seed_demo.py (DEMO data). The app itself is not here: its window is played by a tab that is
// opened as the app opens one, with the word "app" in the address.
//
//   node e2e/leaving.mjs [screenshot-folder]
//
// 1. Nobody is signed in: the page says what goes and what stays, and both ways. In both languages.
// 2. While an order is open it says which one. Then it asks once more, and who it is.
// 3. The account can be kept with one press; until then nothing can be ordered.
// 4. Seven days later it is gone: signed out, no way in, and the shop's order has no name.
// 5. A guest does the same with the order's own link, which opens nothing any more.
// 6. In the app's tab nothing digital is for sale; in the browser's tab beside it everything is, whoever
//    was looked at last. And what the phone reads before a link opens the app.
import { execFileSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { createRequire } from 'node:module';

import { messages } from './name.mjs';
import { accessible, BASE, caller, expect, fits, main, nothingElseWentWrong, PHONE, SHOPS, signIn, until, watch } from './phone.mjs';
import { choosePlace } from './place.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const en = messages('en');
const am = messages('am');
const l = en.leaving;
const SHOP = 'piassa-electronics';
const RUN = randomInt(1e5, 1e6);
const PASSWORD = 'journey-only-password-1';
const COVER = 'iVBORw0KGgoAAAANSUhEUgAAAHgAAABaCAIAAAD8YgW4AAAA4UlEQVR4nO3QQRHAIADAMEDIdCIRWVOx8liioNf57DP43rod8BdGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjL6p6AhINcwbMAAAAAElFTkSuQmCC';
const PYTHON = { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' };
const python = (code, ...args) => execFileSync('uv', ['run', 'python', '-c', code, ...args.map(String)], PYTHON).trim();
const sevenDaysLater = () => python(`
from datetime import UTC, datetime, timedelta
from sqlalchemy import update
from markx.accounts.models import AccountDeletion as D
from markx.core.db import session_scope
from markx.leaving import service
with session_scope() as db:
    db.execute(update(D).where(D.done_at.is_(None), D.called_back_at.is_(None)).values(asked_at=D.asked_at - timedelta(days=8), goes_at=D.goes_at - timedelta(days=8)))
with session_scope() as db:
    print(service.do_due(db, datetime.now(UTC)))
`);
const button = (page, name) => main(page).getByRole('button', { name, exact: true });
const filled = (text, values) => text.replace(/\{(\w+)\}/g, (_, name) => values[name] ?? `{${name}}`);
const shot = async (page, name, lang) => {
  if (!shots) return;
  await page.screenshot({ path: `${shots}/leaving-${name}-phone-${lang}.png`, fullPage: true });
  await page.setViewportSize({ width: 1024, height: 768 });
  await page.waitForTimeout(200);
  await page.screenshot({ path: `${shots}/leaving-${name}-desktop-${lang}.png`, fullPage: true });
  await page.setViewportSize(PHONE.viewport);
};
/** The page in both languages, looked at; it ends in English. */
const looked = async (page, path, name, label) => {
  for (const lang of ['am', 'en']) {
    await page.goto(`${BASE}/${lang}${path}`, { waitUntil: 'networkidle' });
    await accessible(page, `${label} (${lang})`);
    await fits(page, `${label} (${lang})`);
    await shot(page, name, lang);
  }
};
const done = async (answer, what) => {
  const { status, body } = await answer;
  expect(status >= 200 && status < 300, `${what}: ${status} ${JSON.stringify(body)}`);
  return body;
};

const browser = await chromium.launch();
const phone = async (who) => {
  const page = await (await browser.newContext(PHONE)).newPage();
  page.setDefaultTimeout(15_000);
  watch(page, who);
  return page;
};

try {
  const found = await (await fetch(`${BASE}/api/v1/search?q=&lang=en&limit=50`)).json();
  // The cheapest that its rider brings: a new account may order only up to a certain sum at the door.
  const fit = [];
  for (const { slug } of found.results) {
    const { offers } = await (await fetch(`${BASE}/api/v1/catalog/products/${slug}/offers?zone=bole`)).json();
    fit.push(...offers.filter((one) => one.store_slug === SHOP && !one.digital_delivery && one.made_to_order_days === null && one.delivery_method === 'seller_rider'));
  }
  const [offer] = fit.sort((one, other) => one.price_santim - other.price_santim);
  expect(offer, 'the demo shop sells nothing that this journey needs');
  const shop = await phone('shop');
  await shop.goto(`${BASE}/en/sign-in?next=/en/seller`);
  await signIn(shop, SHOPS[SHOP]);
  await shop.waitForURL((url) => !url.pathname.endsWith('/sign-in'));
  const asShop = caller(shop);
  const seller = (await asShop('GET', '/api/v1/me')).body.sellers.find((one) => one.store_slug === SHOP).seller_id;
  // Enough of it for this journey, whatever others bought before.
  await done(asShop('PUT', `/api/v1/seller/${seller}/offers/${offer.offer_id ?? offer.id}/stock`, { on_hand: 40 }), 'the stock');
  const does = async (part, step, body = {}) => done(asShop('POST', `/api/v1/seller/${seller}/orders/${part}/${step}`, body), step);

  // 1. Nobody is signed in.
  const page = await phone('buyer');
  await looked(page, '/delete-account', 'signed-out', 'deleting an account, signed out');
  for (const words of [l.goesTitle, l.staysTitle, l.signInTitle, l.guestTitle]) await main(page).getByRole('heading', { name: words, exact: true }).waitFor();
  expect(!(await button(page, l.button).count()), 'the button stands there for nobody');
  console.log('1 signed out, the page says what goes, what stays, and the two ways, in both languages');

  // 2. An order is open.
  const email = `tigist-${RUN}@journey.example`;
  await done(caller(page)('POST', '/api/v1/auth/email/register', { name: 'Tigist Haile (DEMO)', email, password: PASSWORD, language: 'en' }), 'registering');
  const call = caller(page);
  await page.goto(`${BASE}/en/account?show=help`);
  const areas = await done(call('GET', '/api/v1/delivery/zones'), 'the places');
  const area = JSON.stringify(areas).match(/"id":"([0-9a-f-]{36})"[^{}]*"name_en":"Bole Medhanialem"/)?.[1] ?? JSON.stringify(areas).match(/"name_en":"Bole Medhanialem"[^{}]*"id":"([0-9a-f-]{36})"/)?.[1];
  expect(area, 'Bole Medhanialem is not among the places');
  const address = await done(call('POST', '/api/v1/me/addresses', { recipient_name: 'Tigist Haile', phone: '0911555999', delivery_area_id: area, landmark: 'Demo building, the blue gate', driver_notes: '' }), 'an address');
  await done(call('PUT', `/api/v1/cart/items/${offer.offer_id ?? offer.id}`, { quantity: 1 }), 'the cart');
  const deliveries = [{ store_slug: SHOP, method: 'seller_rider' }];
  const quote = await done(call('POST', '/api/v1/checkout/quote?lang=en', { address_id: address.id, deliveries }), 'the quote');
  const order = await done(call('POST', '/api/v1/checkout', { address_id: address.id, deliveries, payment_method: 'cash', expected_total_santim: quote.grand_total_santim, idempotency_key: `journey-leaving-${RUN}` }), 'the order');
  const part = order.seller_orders[0].id;
  await main(page).getByRole('link', { name: l.accountLink, exact: true }).tap();
  await page.waitForURL(`${BASE}/en/delete-account`);
  await main(page).getByRole('link', { name: filled(l.openOrder, { code: order.code }), exact: true }).waitFor();
  expect(!(await button(page, l.button).count()), 'the button stands there while an order is open');
  await looked(page, '/delete-account', 'first', 'what must be finished first');
  for (const step of ['confirm', 'ready', 'dispatch']) await does(part, step);
  const code = (await done(call('GET', `/api/v1/me/orders/${order.id}`), 'the order')).seller_orders[0].handover_code;
  await does(part, 'handover', { code });
  await does(part, 'payment', { method: 'cash' });
  await done(call('POST', `/api/v1/me/orders/${order.id}/seller-orders/${part}/confirm-received`), 'received');
  // Signed in an hour ago: it asks who it is.
  python(`
from datetime import timedelta
from sqlalchemy import select, update
from markx.accounts.models import Session, User
from markx.core.db import session_scope
import sys
with session_scope() as db:
    who = db.scalar(select(User.id).where(User.email == sys.argv[1]))
    db.execute(update(Session).where(Session.user_id == who).values(created_at=Session.created_at - timedelta(hours=1)))
`, email);
  await looked(page, '/delete-account', 'ready', 'the button');
  await button(page, l.button).tap();
  await main(page).getByText(filled(l.ask, { days: '7' }), { exact: true }).waitFor();
  await shot(page, 'asks', 'en');
  await button(page, l.no).tap();
  await button(page, l.button).tap();
  await page.waitForTimeout(900); // a second tap never answers the question
  await button(page, l.yes).tap();
  const password = main(page).locator('[data-leaving-proof] input[name=password]');
  // The password of the account, and nobody's staff password.
  expect((await main(page).locator('[data-leaving-proof]').innerText()).includes(en.askAgain.password), 'it asks for another password');
  await password.fill('not the password at all');
  await button(page, en.askAgain.go).tap();
  await main(page).getByRole('alert').first().waitFor();
  expect((await call('GET', '/api/v1/me/deletion')).body.goes_at === null, 'it was noted without the password');
  await password.fill(PASSWORD);
  await accessible(page, 'who is it (en)');
  await shot(page, 'password', 'en');
  await button(page, en.askAgain.go).tap();
  await main(page).getByRole('heading', { name: l.goingTitle, exact: true }).waitFor();
  await main(page).getByText(l.asked, { exact: true }).waitFor();
  console.log('2 an open order stands in the way and is named; then it asks once more, and for the password');

  // 3. It can be kept.
  await looked(page, '/delete-account', 'going', 'an account that is about to go');
  await done(call('PUT', `/api/v1/cart/items/${offer.offer_id ?? offer.id}`, { quantity: 1 }), 'the cart');
  const refused = await call('POST', '/api/v1/checkout', { address_id: address.id, deliveries, payment_method: 'cash', expected_total_santim: quote.grand_total_santim, idempotency_key: `journey-leaving-again-${RUN}` });
  expect(refused.status === 409 && refused.body.error.code === 'account_going', `ordering: ${refused.status}`);
  await button(page, l.keep).tap();
  await main(page).getByText(l.kept, { exact: true }).waitFor();
  await button(page, l.button).waitFor();
  console.log('3 one press keeps the account; until then it can order nothing');

  // 4. Seven days later.
  await button(page, l.button).tap();
  await page.waitForTimeout(900);
  await button(page, l.yes).tap();
  await main(page).getByRole('heading', { name: l.goingTitle, exact: true }).waitFor();
  expect(Number(sevenDaysLater()) >= 1, 'it was not deleted');
  await page.goto(`${BASE}/en/orders`);
  await page.waitForURL(/\/en\/sign-in/);
  const again = await call('POST', '/api/v1/auth/email/sign-in', { email, password: PASSWORD });
  expect(again.status === 401 || again.status === 400, `signing in again: ${again.status}`);
  await shop.goto(`${BASE}/en/seller/${seller}/orders/${part}`, { waitUntil: 'networkidle' });
  const seen = await main(shop).innerText();
  expect(seen.includes(order.code) && !/Tigist|0911 ?555 ?999|blue gate/.test(seen), `the shop still reads who it was: ${seen}`);
  await accessible(shop, "a shop's order whose buyer is gone (en)");
  await shot(shop, 'the-shops-order', 'en');
  console.log('4 seven days later: signed out, no way in, and the order of the shop names nobody');

  // 5. A guest.
  const guest = await phone('guest');
  await guest.goto(`${BASE}/en`);
  await done(caller(guest)('PUT', `/api/v1/cart/items/${offer.offer_id ?? offer.id}`, { quantity: 1 }), 'the cart of a guest');
  await guest.goto(`${BASE}/en/checkout/guest`);
  await guest.locator('input[name=recipient]').fill('Dawit Alemu');
  await guest.locator('input[name=phone]').fill(`09${randomInt(1e7, 9.9e7)}`);
  await guest.locator('input[name=landmark]').fill('Demo building, the green door');
  await choosePlace(guest, 'Bole Medhanialem');
  await button(guest, en.checkout.review).first().tap();
  await main(guest).getByRole('button', { name: new RegExp(`^${en.checkout.place}`) }).tap();
  const link = guest.locator('a[href*="/track/"]').first();
  await link.waitFor();
  const track = (await link.getAttribute('href')).replace(/^https?:\/\/[^/]+/, '');
  await guest.goto(`${BASE}${track}`);
  const theirs = (await done(asShop('GET', `/api/v1/seller/${seller}/orders`), 'the orders of the shop'));
  const newest = (theirs.orders ?? theirs).find((one) => one.status === 'placed').id;
  await does(newest, 'confirm');
  await does(newest, 'ready');
  await does(newest, 'dispatch');
  await guest.reload();
  const door = (await main(guest).locator('[data-handover-code]').innerText()).match(/\d[\d ]{4,}\d/)[0].replaceAll(' ', '');
  await does(newest, 'handover', { code: door });
  await does(newest, 'payment', { method: 'cash' });
  python(`
from datetime import UTC, datetime, timedelta
from markx.core.db import session_scope
from markx.orders import service
with session_scope() as db:
    service.complete_after_problem_window(db, now=datetime.now(UTC) + timedelta(days=4))
`);
  await guest.reload();
  await main(guest).getByRole('link', { name: l.orderLink, exact: true }).tap();
  await guest.waitForURL(/\/track\/[0-9a-f-]{36}\/delete\?/);
  await looked(guest, new URL(guest.url()).pathname.slice(3) + new URL(guest.url()).search, 'guest', "deleting from a guest's order");
  await button(guest, l.orderButton).tap();
  await guest.waitForTimeout(900);
  await button(guest, l.yes).tap();
  await main(guest).getByRole('heading', { name: l.orderGoingTitle, exact: true }).waitFor();
  expect(Number(sevenDaysLater()) >= 1, "the guest's order was not done");
  await guest.goto(`${BASE}${track}`);
  expect(!(await guest.content()).includes('Dawit') && (await main(guest).getByRole('heading').first().innerText()) !== '', 'the link still opens the order');
  console.log("5 a guest's order: the same with its own link, which then opens nothing");

  // 6. The app beside the browser.
  const listing = await shop.evaluate(async ([id, run, cover]) => {
    const csrf = decodeURIComponent((document.cookie.split('; ').find((c) => c.startsWith('markx_csrf=')) || '=').split('=')[1]);
    await fetch(`/api/v1/seller/${id}/buyer-payment-account`, { method: 'PUT', headers: { 'Content-Type': 'application/json', 'X-MarkX-Client': 'web', 'X-CSRF-Token': csrf }, body: JSON.stringify({ kind: 'telebirr', account_name: 'Piassa Electronics (DEMO)', account_number: '0911 000 998' }) });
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
  }, [seller, RUN, COVER]);
  expect(listing.status === 201, `the listing: ${listing.status} ${JSON.stringify(listing.body)}`);
  python('from markx.worker import runner; runner.main(["--once"]); runner.main(["--once"])');
  const context = await browser.newContext(PHONE);
  const site = await context.newPage();
  const app = await context.newPage();
  watch(site, 'browser');
  watch(app, 'app');
  const title = `Course code ${RUN} (DEMO)`;
  const search = `/en/search?q=Course+code+${RUN}`;
  // The app asked for a page that never came, as on a poor network: the browser does not take its place.
  await context.request.get(`${BASE}/en?app=1`);
  await site.goto(`${BASE}${search}`);
  const there = (tab) => main(tab).getByText(title).count();
  expect(await there(site), 'the browser does not find the key');
  await app.bringToFront();
  await app.goto(`${BASE}${search}&app=1`);
  await app.waitForURL((url) => !url.searchParams.has('app'));
  await app.waitForLoadState('networkidle');
  expect(!new URL(app.url()).searchParams.has('app'), 'the word stays in the address');
  // The page says for whom it was made; one that was made for the browser the tab asks for again by itself.
  await until(app, () => document.querySelector('main')?.dataset.app === '1', undefined, 'the page in the app was made for the browser');
  expect(!(await there(app)), 'the app shows a digital product');
  // Now and then the browser writes the word a moment after the page was asked for, and the page is made for the
  // browser: played here. The tab sees it, and asks again.
  let late = true;
  await app.route((url) => url.pathname === '/en/search', async (route) => {
    const headers = await route.request().allHeaders();
    if (late) headers.cookie = (headers.cookie ?? '').replace(/(?:^|; )(?:markx_|__Host-)shell=app/, '');
    late = false;
    await route.continue({ headers });
  });
  await app.goto(`${BASE}${search}`);
  await until(app, (words) => !document.querySelector('main').innerText.includes(words) && document.querySelector('main').dataset.app === '1', title, 'the app keeps a page that was made for the browser');
  await app.unroute((url) => url.pathname === '/en/search');
  // A page that leads on, as to signing in: the tab is the app's all the same.
  const second = await context.newPage();
  watch(second, 'app');
  await second.goto(`${BASE}/en/orders?app=1`, { waitUntil: 'networkidle' });
  expect(new URL(second.url()).pathname === '/en/sign-in' && await second.evaluate(() => sessionStorage.getItem('markx_app')), 'the tab forgot on the way that it is the app');
  await second.goto(`${BASE}${search}`);
  expect(!(await there(second)), 'the app sells a digital product after a page that led on');
  await second.close();
  await app.bringToFront();
  await app.goto(`${BASE}/en/p/${listing.body.slug}`);
  await main(app).locator('[data-not-here]').waitFor();
  expect(!(await button(app, en.product.addToCart ?? 'Add to cart').count()), 'the app sells a digital product');
  await accessible(app, 'a digital product in the app (en)');
  await shot(app, 'digital-in-the-app', 'en');
  await app.goto(`${BASE}/am/p/${listing.body.slug}`);
  await shot(app, 'digital-in-the-app', 'am');
  // The tab beside it is the browser, also when its page was asked for while the app was looked at.
  await site.bringToFront();
  await site.goto(`${BASE}/en/p/${listing.body.slug}`);
  await main(site).locator('[data-only-here]').waitFor();
  await shot(site, 'digital-on-the-site', 'en');
  await app.bringToFront();
  await app.goto(`${BASE}${search}`);
  await until(app, (words) => !document.querySelector('main').innerText.includes(words), title, 'the app shows it after the browser was looked at');
  // What the phone reads before a link opens the app.
  const links = async () => (await fetch(`${BASE}/.well-known/assetlinks.json`)).json();
  const before = python('from markx.core import settings_store as s\nfrom markx.core.db import session_scope\nwith session_scope() as db: print(s.get_text(db, "app.trusted"))');
  const print = Array.from({ length: 32 }, (_, at) => at.toString(16).padStart(2, '0')).join(':').toUpperCase();
  const set = (value) => python('import sys\nfrom markx.core import settings_store as s\nfrom markx.core.db import session_scope\nwith session_scope() as db: s.set_setting(db, "app.trusted", sys.argv[1])', value);
  set(`com.example.app ${print}`);
  const [one] = await links();
  expect(one.target.package_name === 'com.example.app' && one.target.sha256_cert_fingerprints[0] === print && one.relation[0] === 'delegate_permission/common.handle_all_urls', `what the phone reads: ${JSON.stringify(one)}`);
  set(before);
  console.log('6 nothing digital is for sale in the app, and everything in the browser beside it; the site says which app is its own');

  // The question for the password, a wrong one, the order of an account that goes, and signing in to one that is gone.
  nothingElseWentWrong([['buyer', 422], ['buyer', 400], ['buyer', 409], ['buyer', 401], ['buyer', 401]]);
  expect(am.leaving.title, 'no Amharic');
  console.log('leaving ok');
} finally {
  await browser.close();
}
