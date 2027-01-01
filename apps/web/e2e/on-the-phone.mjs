// MarkX on a phone (D-203): news without Telegram, the home screen, and a page without a network. In a
// real browser against a running API (8000) and web app (3000) filled by scripts/seed_demo.py (DEMO
// data). The browser maker's service is played: the browser is given an address there, and what the
// worker hands over for it is laid before the page's own program for the phone. Nothing leaves this
// machine, and nothing here proves how a real phone behaves.
//
//   node e2e/on-the-phone.mjs [screenshot-folder]
//
// 1. Whoever arrives is asked for nothing.
// 2. The network breaks off while an order is sent; what was typed stays, the page says so in both
//    languages, and goes on by itself. Again, with an order that arrived while its answer did not.
//    There is one order each time.
// 3. After the order: news on this phone with one press, and the icon for the home screen, once.
// 4. The news come while no page is open, and open the order. Never the code for the door.
// 5. At the door there is no network: the code is there, and what is no order says what to do. After
//    signing out it is gone.
// 6. A guest's order: the same, with its own link.
// 7. A shop hears of a new order.
// 8. A new version is taken in when somebody comes back to the page, and not over something typed.
// 9. One setting takes all of it away.
import { randomInt } from 'node:crypto';
import { execFileSync } from 'node:child_process';
import { createServer, request as ask } from 'node:http';
import { createRequire } from 'node:module';
import { connect } from 'node:net';

import { BRAND, messages } from './name.mjs';
import { accessible, BASE, caller, connection, expect, main, nothingElseWentWrong, PHONE, SHOPS, signIn, until, watch } from './phone.mjs';
import { choosePlace } from './place.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const W = { en: messages('en'), am: messages('am') };
const { en, am } = W;
const SHOP = 'piassa-electronics';
const PYTHON = { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' };
const python = (code, ...args) => execFileSync('uv', ['run', 'python', '-c', code, ...args.map(String)], PYTHON);
const work = () => python('from markx.worker import runner; runner.main(["--once"]); runner.main(["--once"])');
/** What the phone's service was given for one browser. */
const sent = (endpoint) => JSON.parse(python(`
import json, sys
from markx.phones.sender import read_dev_phone_outbox
print(json.dumps([one for one in read_dev_phone_outbox() if one["endpoint"] == sys.argv[1]]))
`, endpoint));
const button = (page, name) => main(page).getByRole('button', { name, exact: true });
const shot = async (page, name, lang, both = true) => {
  if (!shots) return;
  await page.screenshot({ path: `${shots}/on-the-phone-${name}-phone-${lang}.png`, fullPage: true });
  if (!both) return;
  await page.setViewportSize({ width: 1024, height: 768 });
  await page.waitForTimeout(200);
  await page.screenshot({ path: `${shots}/on-the-phone-${name}-desktop-${lang}.png`, fullPage: true });
  await page.setViewportSize(PHONE.viewport);
};

// The whole browser, without a window: the small one for journeys shows no news.
const browser = await chromium.launch({ channel: 'chromium' });
/** The phone's own line to the site, which the journey can cut: everything of this browser goes through it,
 * also what the phone's program asks for in the moment in which the browser has just started it anew. */
async function lineOf() {
  const sockets = new Set();
  const line = { up: true };
  const server = createServer((request, answer) => {
    const on = ask(request.url, { method: request.method, headers: request.headers }, (got) => {
      answer.writeHead(got.statusCode, got.rawHeaders.reduce((all, word, at, raw) => (at % 2 ? all : [...all, [word, raw[at + 1]]]), []));
      got.pipe(answer);
    });
    on.on('error', () => answer.destroy());
    answer.on('close', () => on.destroy());
    request.pipe(on);
  });
  server.on('connect', (request, socket, first) => {
    const [host, port] = request.url.split(':');
    if (`http://${host}:${port}` !== BASE) return socket.destroy();
    const on = connect(Number(port), host, () => { socket.write('HTTP/1.1 200 OK\r\n\r\n'); if (first.length) on.write(first); on.pipe(socket).pipe(on); });
    on.on('error', () => socket.destroy());
    socket.on('close', () => on.destroy());
  });
  server.on('connection', (socket) => {
    if (!line.up) return socket.destroy();
    sockets.add(socket);
    socket.on('close', () => sockets.delete(socket)).on('error', () => socket.destroy());
  });
  await new Promise((go) => server.listen(0, '127.0.0.1', go));
  server.unref();
  line.cut = () => { line.up = false; for (const socket of sockets) socket.destroy(); };
  line.back = () => { line.up = true; };
  line.proxy = { server: `http://127.0.0.1:${server.address().port}`, bypass: '<-loopback>' };
  return line;
}
/** A phone whose browser can say yes: its address at the browser maker's service is made up. */
async function phoneOf(who, more = {}) {
  const line = await lineOf();
  const context = await browser.newContext({ ...PHONE, permissions: ['notifications'], proxy: line.proxy, ...more });
  context.setDefaultTimeout(15_000);
  const endpoint = `https://fcm.googleapis.com/fcm/send/journey-${who}-${randomInt(1e12)}`;
  await context.addInitScript((address) => {
    const at = 'journey-phone';
    const make = async (key) => {
      const pair = await crypto.subtle.generateKey({ name: 'ECDH', namedCurve: 'P-256' }, true, ['deriveBits']);
      const text = (bytes) => btoa(String.fromCharCode(...new Uint8Array(bytes))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
      return { point: text(await crypto.subtle.exportKey('raw', pair.publicKey)), secret: text(crypto.getRandomValues(new Uint8Array(16))), key };
    };
    const as = (kept) => kept && { endpoint: address, options: { applicationServerKey: Uint8Array.from(kept.key).buffer }, toJSON: () => ({ endpoint: address, keys: { p256dh: kept.point, auth: kept.secret } }), unsubscribe: async () => { localStorage.removeItem(at); return true; } };
    PushManager.prototype.getSubscription = async () => as(JSON.parse(localStorage.getItem(at) ?? 'null'));
    PushManager.prototype.subscribe = async ({ applicationServerKey, userVisibleOnly }) => {
      if (!userVisibleOnly) throw new Error('news that are not shown');
      const kept = await make([...new Uint8Array(applicationServerKey)]);
      localStorage.setItem(at, JSON.stringify(kept));
      return as(kept);
    };
  }, endpoint);
  const page = await context.newPage();
  watch(page, who);
  return { who, context, page, endpoint, line };
}
/** The program of the site for this phone runs, and has this page. */
const has = (page) => page.waitForFunction(() => navigator.serviceWorker?.controller);
/** Nothing gets through, for the page and for the phone's program. */
const cut = async ({ context, line }) => { connection.drop(); line.cut(); await context.setOffline(true); };
const back = async ({ context, line }) => { line.back(); await context.setOffline(false); };
/** The browser maker's service wakes the phone. */
async function wakes({ context, page }, message) {
  const cdp = await context.newCDPSession(page);
  const found = new Promise((done) => cdp.on('ServiceWorker.workerRegistrationUpdated', ({ registrations }) => { const one = registrations.find((it) => !it.isDeleted && it.scopeURL.startsWith(BASE)); if (one) done(one.registrationId); }));
  await cdp.send('ServiceWorker.enable');
  await cdp.send('ServiceWorker.deliverPushMessage', { origin: BASE, registrationId: await found, data: JSON.stringify(message) });
  await cdp.detach();
}
/** What a message says and where it leads: not the address of the phone or its mark, which are made by chance. */
const says = ({ title, body, path }) => JSON.stringify([title, body, path.replace(/[0-9a-f-]{36}/g, '…')]);
/** From now on the phone's program keeps in hand what it shows, with how many of the same mark stand there
 * then. A browser without a window takes each message off after some seconds, as a phone does with a banner:
 * whoever looks later finds nothing. */
const keepsWhatItShows = (program) => program.evaluate(() => {
  self.taken = [];
  const show = self.registration.showNotification.bind(self.registration);
  self.registration.showNotification = async (title, how) => {
    await show(title, how);
    let there = [];
    for (let looks = 0; looks < 40 && !there.length; looks += 1) {
      there = await self.registration.getNotifications({ tag: how.tag });
      if (!there.length) await new Promise((go) => setTimeout(go, 25));
    }
    self.taken.push({ title, one: there.at(-1), many: there.length });
  };
});
/** As when the browser says that it can put the site on the home screen. */
const canStand = (page) => page.evaluate(() => {
  const event = new Event('beforeinstallprompt', { cancelable: true });
  event.prompt = async () => { window.asked = (window.asked ?? 0) + 1; return { outcome: 'accepted' }; };
  dispatchEvent(event);
  return event.defaultPrevented;
});
const orders = async (page) => (await caller(page)('GET', '/api/v1/me/orders')).body;

try {
  const search = await (await fetch(`${BASE}/api/v1/search?q=&lang=en&limit=50`)).json();
  let offer;
  for (const { slug } of search.results) {
    const { offers } = await (await fetch(`${BASE}/api/v1/catalog/products/${slug}/offers?zone=bole`)).json();
    const one = offers.find((it) => it.store_slug === SHOP && it.in_stock && !it.digital_delivery && it.made_to_order_days === null && it.delivery_method === 'seller_rider');
    if (one) { offer = one.offer_id ?? one.id; break; }
  }
  expect(offer, 'the demo shop sells nothing that this journey needs');
  const shop = await phoneOf('shop');
  await shop.page.goto(`${BASE}/en/sign-in?next=/en/seller`);
  await signIn(shop.page, SHOPS[SHOP]);
  await shop.page.waitForURL((url) => !url.pathname.endsWith('/sign-in'));
  const seller = (await caller(shop.page)('GET', '/api/v1/me')).body.sellers.find((one) => one.store_slug === SHOP).seller_id;
  // Enough of it for this journey, whatever the ones before it have bought.
  const counted = await caller(shop.page)('PUT', `/api/v1/seller/${seller}/offers/${offer}/stock`, { on_hand: 40 });
  expect(counted.status === 200, `the stock: ${counted.status} ${JSON.stringify(counted.body)}`);
  const does = async (part, ...steps) => { for (const step of steps) { const { status, body } = await caller(shop.page)('POST', `/api/v1/seller/${seller}/orders/${part}/${step}`, step === 'delivery-failed' ? { reason: 'Demo: nobody opened the door.' } : {}); expect(status === 200, `${step}: ${status} ${JSON.stringify(body)}`); } };

  // 1. On arrival.
  const buyer = await phoneOf('buyer');
  const { page } = buyer;
  await page.goto(`${BASE}/en`);
  await has(page);
  expect(await canStand(page), 'the browser asks about the home screen by itself');
  expect(!(await page.locator('[data-home-screen], [data-on-this-phone]').count()), 'whoever arrives is asked');
  console.log('1 whoever arrives is asked for nothing');

  // 2. The network breaks off.
  await page.goto(`${BASE}/en/register`);
  await page.locator('input[name=name]').fill('Hanna Bekele (DEMO)');
  const email = `hanna-${randomInt(1e9)}@journey.example`;
  await page.locator('input[name=email]').fill(email);
  await page.locator('input[name=password]').first().fill('journey-only-password-1');
  await page.getByRole('button', { name: en.email.create, exact: true }).tap();
  await page.waitForURL(/\/en\/account/);
  const cart = async () => expect((await caller(page)('PUT', `/api/v1/cart/items/${offer}`, { quantity: 1 })).status === 200, 'the cart');
  await cart();
  await page.goto(`${BASE}/en/checkout`);
  await has(page);
  await page.locator('input[name=recipient]').fill('Hanna Bekele');
  await page.locator('input[name=phone]').fill(`09${randomInt(1e7, 9.9e7)}`);
  await page.locator('input[name=landmark]').fill('Demo building, second floor');
  const bar = page.locator('[data-no-network]');
  await cut(buyer);
  await bar.waitFor();
  for (const { phone } of [en, am]) expect((await bar.innerText()).includes(phone.gone.replaceAll('[[brand]]', BRAND)), 'the page says it in one language only');
  // A link would lose what was typed.
  await page.locator('a[href="/en/help"]:visible').last().tap();
  await page.waitForTimeout(500);
  expect(page.url() === `${BASE}/en/checkout` && await page.locator('input[name=landmark]').inputValue() === 'Demo building, second floor', 'what was typed is lost');
  await shot(page, 'no-network-bar', 'en');
  await back(buyer);
  await page.getByText(en.phone.back, { exact: true }).waitFor();
  await choosePlace(page, 'Bole Medhanialem');
  await button(page, en.checkout.saveAddress).tap();
  await button(page, en.checkout.review).first().tap();
  const place = main(page).getByRole('button', { name: new RegExp(`^${en.checkout.place}`) });
  await place.waitFor();
  await cut(buyer);
  await place.tap();
  await main(page).getByRole('alert').first().waitFor();
  await page.waitForTimeout(1_000);
  await back(buyer);
  // Nobody presses anything.
  await page.waitForURL(/\/en\/orders\/[0-9a-f-]{36}/);
  expect((await orders(page)).length === 1, 'the order did not arrive once');
  const first = page.url().split('/').at(-1).split('?')[0];
  // A new account may have one order open at a time (D-108).
  const old = (await caller(page)('GET', `/api/v1/me/orders/${first}`)).body.seller_orders[0].id;
  expect((await caller(page)('POST', `/api/v1/me/orders/${first}/seller-orders/${old}/cancel`, { reason: null })).status === 200, 'cancelling');
  // The same, but it had arrived: only the answer is lost, and the phone believes that all is well.
  await cart();
  await page.goto(`${BASE}/en/checkout`);
  await button(page, en.checkout.review).first().tap();
  await place.waitFor();
  let lost = 0;
  await page.route(/\/api\/v1\/checkout\?/, async (route) => {
    if (route.request().method() !== 'POST' || lost++) return route.continue();
    await route.fetch();
    return route.abort('internetdisconnected');
  });
  await page.route('**/healthz', (route) => (lost < 2 && Date.now() < end ? route.abort('internetdisconnected') : route.continue()));
  const end = Date.now() + 8_000;
  await place.tap();
  await bar.waitFor();
  await page.waitForURL((url) => /\/en\/orders\/[0-9a-f-]{36}/.test(url.pathname) && !url.pathname.includes(first), { timeout: 30_000 });
  expect(lost === 2, `sent ${lost} times`);
  expect((await orders(page)).length === 2, 'an order whose answer was lost was made twice');
  await page.unrouteAll();
  connection.back();
  console.log('2 the network broke off twice in the middle of an order: what was typed stayed, and there is one order each time');

  // 3. After the order.
  const order = page.url().split('/').at(-1).split('?')[0];
  const here = page.locator('[data-on-this-phone]');
  await here.waitFor();
  await canStand(page);
  const home = page.locator('[data-home-screen=ask]');
  await home.waitFor();
  await accessible(page, 'an order, with news on this phone and the home screen (en)');
  await shot(page, 'offered', 'en');
  await home.getByRole('button', { name: en.phone.homeYes }).tap();
  await page.getByText(en.phone.homeDone.replaceAll('[[brand]]', BRAND)).waitFor();
  expect(await page.evaluate(() => window.asked) === 1, 'the browser was not asked once');
  await here.getByRole('button', { name: en.phone.yes }).tap();
  await page.locator('[data-on-this-phone=on]').waitFor();
  await accessible(page, 'news come to this phone (en)');
  await shot(page, 'on', 'en');
  await page.goto(`${BASE}/am/orders/${order}`);
  await page.locator('[data-on-this-phone=on]').waitFor();
  await canStand(page);
  await page.waitForTimeout(500);
  expect(!(await page.locator('[data-home-screen]').count()), 'the home screen is offered twice');
  await shot(page, 'on', 'am');
  await page.goto(`${BASE}/en/account?show=messages`);
  await page.locator('[data-on-this-phone=on]').waitFor();
  await accessible(page, 'the account page (en)');
  await shot(page, 'account', 'en');
  console.log('3 after the order one press says yes to news, and the home screen is offered once');

  // 4. The news.
  const part = (await caller(page)('GET', `/api/v1/me/orders/${order}`)).body.seller_orders[0].id;
  await does(part, 'confirm', 'ready');
  await does(part, 'dispatch');
  work();
  const news = sent(buyer.endpoint);
  expect(news.length >= 1 && news.every((one) => one.path === `/en/orders/${order}`), `the phone's service got ${JSON.stringify(news)}`);
  const detail = (await caller(page)('GET', `/api/v1/me/orders/${order}`)).body;
  const code = detail.seller_orders[0].handover_code;
  expect(code && !news.map(says).join().includes(code), 'the news say the code for the door');
  const last = news.at(-1);
  const program = buyer.context.serviceWorkers()[0];
  await keepsWhatItShows(program);
  const taken = async (many) => {
    for (const end = Date.now() + 15_000; Date.now() < end;) {
      const all = await program.evaluate(() => self.taken.map(({ title, one, many }) => ({ title, many, body: one?.body })));
      if (all.length >= many) return all;
      await page.waitForTimeout(100);
    }
    throw new Error(`the phone shows no ${many} messages`);
  };
  await wakes(buyer, last);
  await wakes(buyer, last); // the same twice
  const list = await taken(2);
  expect(list.length === 2 && list.every((one) => one.many === 1 && one.title === last.title && one.body === last.body), `the phone shows ${JSON.stringify(list)}`);
  await wakes(buyer, { ...last, tag: 'x', title: 'x', path: 'https://evil.example/' });
  await taken(3);
  const [opens, leads] = await program.evaluate(async () => {
    const all = [];
    for (const { one } of self.taken.slice(1)) {
      const opened = [];
      self.clients.openWindow = async (to) => { opened.push(to); };
      self.dispatchEvent(new NotificationEvent('notificationclick', { notification: one }));
      await new Promise((go) => setTimeout(go, 300));
      all.push(opened);
    }
    return all;
  });
  expect(opens.length === 1 && opens[0] === `${BASE}/en/orders/${order}`, `pressed, it opens ${opens}`);
  expect(leads.length === 1 && leads[0] === `${BASE}/`, `news lead to another site: ${leads}`);
  console.log('4 the news come while no page is open, once, and open the order');

  // 5. At the door.
  await page.goto(`${BASE}/en/orders/${order}`);
  await main(page).locator('[data-handover-code]').waitFor();
  await until(page, async (key) => (await (await caches.open(key)).keys()).length === 1, 'markx-mine', 'the phone kept no code');
  await cut(buyer);
  await page.goto(`${BASE}/en/orders/${order}`);
  const codes = page.locator('.code');
  expect((await codes.innerText()).replaceAll(/\s/g, '') === code, 'the code is not there without a network');
  const text = await main(page).innerText();
  expect(!/Hanna|0911|\+251|Demo building/.test(text), 'more than the code stands there');
  await accessible(page, 'the code without a network (en)');
  await shot(page, 'code-without-network', 'en');
  await page.goto(`${BASE}/am/cart`);
  for (const { phone } of [en, am]) await page.getByText(phone.goneTitle, { exact: true }).waitFor();
  await accessible(page, 'a page without a network (both languages)');
  await shot(page, 'no-network', 'am');
  await page.getByRole('link', { name: detail.code }).first().tap();
  await codes.waitFor();
  await page.goto(`${BASE}/en/orders`);
  await page.getByText(en.phone.goneTitle, { exact: true }).waitFor();
  await back(buyer);
  await main(page).getByRole('heading', { name: en.orders.title, exact: true }).waitFor();
  // Signed out on every device, from another one: the next page takes the code away here too.
  const kept = () => page.evaluate(async () => (await caches.has('markx-mine')) && (await (await caches.open('markx-mine')).keys()).length);
  expect(await kept(), 'no code is kept');
  const elsewhere = await phoneOf('elsewhere');
  await elsewhere.page.goto(`${BASE}/en/help`);
  const signsIn = async (there) => expect((await caller(there)('POST', '/api/v1/auth/email/sign-in', { email, password: 'journey-only-password-1' })).status === 200, 'signing in');
  await signsIn(elsewhere.page);
  expect((await caller(elsewhere.page)('POST', '/api/v1/auth/sign-out-everywhere')).status === 200, 'signing out everywhere');
  await page.goto(`${BASE}/en`);
  await until(page, async () => !(await caches.has('markx-mine')), undefined, 'the code stays after the sign-in was ended on another phone');
  await signsIn(page);
  await page.goto(`${BASE}/en/orders/${order}`);
  await main(page).locator('[data-handover-code]').waitFor();
  await until(page, async () => (await (await caches.open('markx-mine')).keys()).length > 0, undefined, 'the code is not kept again');
  const again = page.locator('[data-on-this-phone=off]');
  await page.goto(`${BASE}/en/account`);
  if (await again.count()) { await again.getByRole('button', { name: en.phone.yes }).tap(); await page.locator('[data-on-this-phone=on]').waitFor(); }
  await page.getByRole('button', { name: en.auth.signOut }).first().tap();
  await page.waitForURL(`${BASE}/en`);
  await cut(buyer);
  await page.goto(`${BASE}/en/orders/${order}`);
  await page.getByText(en.phone.goneTitle, { exact: true }).waitFor();
  expect(!(await page.content()).includes(code), 'the code is still there after signing out');
  await back(buyer);
  await page.waitForURL(/sign-in/);
  connection.back();
  await does(part, 'delivery-failed');
  work();
  expect(sent(buyer.endpoint).length === news.length, 'the phone hears news after signing out');
  console.log('5 at the door the code is there without a network, and after signing out it is gone');

  // 6. A guest.
  const guest = await phoneOf('guest');
  await guest.page.goto(`${BASE}/am`);
  expect((await caller(guest.page)('PUT', `/api/v1/cart/items/${offer}`, { quantity: 1 })).status === 200, 'the cart of a guest');
  await guest.page.goto(`${BASE}/am/checkout/guest`);
  await guest.page.locator('input[name=recipient]').fill('Dawit Alemu');
  await guest.page.locator('input[name=phone]').fill(`09${randomInt(1e7, 9.9e7)}`);
  await guest.page.locator('input[name=landmark]').fill('Demo building');
  await choosePlace(guest.page, 'Bole Medhanialem');
  await button(guest.page, am.checkout.review).first().tap();
  await main(guest.page).getByRole('button', { name: new RegExp(`^${am.checkout.place}`) }).tap();
  const theirs = guest.page.locator('[data-on-this-phone]');
  await theirs.waitFor();
  await accessible(guest.page, "a guest's order (am)");
  await shot(guest.page, 'guest', 'am');
  await theirs.getByRole('button', { name: am.phone.yes }).tap();
  await guest.page.locator('[data-on-this-phone=on]').waitFor();
  const link = await guest.page.locator('a[href*="/track/"]').first().getAttribute('href');
  const track = new URL(link, BASE);
  const of = `/api/v1/track/${track.pathname.split('/').at(-1)}${track.search}`;
  const guestPart = (await caller(guest.page)('GET', of)).body.seller_orders[0].id;
  await does(guestPart, 'confirm', 'ready', 'dispatch');
  work();
  const heard = sent(guest.endpoint);
  expect(heard.length >= 1 && heard.every(({ path }) => path.startsWith(`${track.pathname}?`)), `a guest's news: ${JSON.stringify(heard)}`);
  // The news open the order by a link of their own, which ends when the first one does.
  await guest.page.goto(BASE + heard.at(-1).path);
  await main(guest.page).locator('[data-handover-code]').waitFor();
  await until(guest.page, async (key) => (await (await caches.open(key)).keys()).length === 1, 'markx-kept', 'the phone kept no code of the guest');
  await cut(guest);
  await guest.page.goto(BASE + heard.at(-1).path);
  await guest.page.locator('.code').waitFor();
  await shot(guest.page, 'code-without-network', 'am');
  await back(guest);
  await main(guest.page).locator('[data-handover-code]').waitFor();
  connection.back();
  console.log('6 a guest hears of the order on the phone, and has its code at the door');

  // 7. A shop.
  await shop.page.goto(`${BASE}/en/seller/${seller}`);
  const day = shop.page.locator('[data-on-this-phone]');
  await day.waitFor();
  await accessible(shop.page, "a shop's first page (en)");
  await shot(shop.page, 'shop', 'en');
  await day.getByRole('button', { name: en.phone.yes }).tap();
  await shop.page.locator('[data-on-this-phone=on]').waitFor();
  const other = await phoneOf('other');
  await other.page.goto(`${BASE}/en`);
  await caller(other.page)('PUT', `/api/v1/cart/items/${offer}`, { quantity: 1 });
  await other.page.goto(`${BASE}/en/checkout/guest`);
  await other.page.locator('input[name=recipient]').fill('Sara Alemu');
  await other.page.locator('input[name=phone]').fill(`09${randomInt(1e7, 9.9e7)}`);
  await other.page.locator('input[name=landmark]').fill('Demo building');
  await choosePlace(other.page, 'Bole Medhanialem');
  await button(other.page, en.checkout.review).first().tap();
  await main(other.page).getByRole('button', { name: new RegExp(`^${en.checkout.place}`) }).tap();
  await other.page.locator('a[href*="/track/"]').first().waitFor();
  work();
  const [ring] = sent(shop.endpoint);
  expect(ring?.urgent && new RegExp(`^/(am|en)/seller/${seller}/orders/`).test(ring.path) && !/Sara|\+251|09\d{8}/.test(says(ring)), `the shop's phone got ${JSON.stringify(ring)}`);
  // A price that did not arrive waits for a press: it may be another one by now.
  await shop.page.goto(`${BASE}/en/seller/${seller}/offers`);
  const row = main(shop.page).locator('li').filter({ has: shop.page.locator('input[name=price]') }).first();
  const field = row.locator('input[name=price]');
  const before = await field.inputValue();
  await field.fill('111');
  await cut(shop);
  await row.getByRole('button', { name: en.seller.save, exact: true }).tap();
  await row.getByRole('alert').waitFor();
  await back(shop);
  await shop.page.waitForTimeout(12_000);
  expect(await row.locator('[data-retry]').isVisible(), 'the page sent a price by itself');
  await shop.page.reload();
  expect(await field.inputValue() === before, 'the price was changed without a press');
  connection.back();
  console.log("7 a shop's phone rings for a new order, without the buyer's name or number");

  // 8. A new version.
  await other.page.goto(`${BASE}/en`);
  await has(other.page);
  const news8 = async () => {
    await other.page.evaluate(() => { window.before = true; navigator.serviceWorker.dispatchEvent(new Event('controllerchange')); });
    await other.page.waitForFunction(() => window.markxGone?.again);
    await other.page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
    await other.page.waitForTimeout(1_000);
    return other.page.evaluate(() => window.before === undefined).catch(() => true);
  };
  await other.page.reload();
  await other.page.locator('header input[type=search]').first().fill('something typed');
  expect(!(await news8()), 'the page was read anew over something typed');
  await other.page.reload();
  await has(other.page);
  expect(await news8(), 'the page of the old version stays');
  console.log('8 a new version is taken in when somebody comes back, and never over something typed');

  // 9. Switched off.
  python('from markx.core import settings_store\nfrom markx.core.db import session_scope\nwith session_scope() as db: settings_store.set_setting(db, "phone.enabled", False)');
  await guest.page.waitForTimeout(5_500); // so long the web server keeps the answer of before
  await guest.page.goto(`${BASE}/am`);
  await until(guest.page, async () => (await caches.keys()).length === 0 && !(await navigator.serviceWorker.getRegistration())?.active, null, 'the phone still keeps something');
  expect((await (await fetch(`${BASE}/manifest.webmanifest`)).json()).display === 'browser', 'the icon still opens a window of its own');
  await guest.page.goto(track.href);
  await guest.page.waitForTimeout(1_500);
  expect(!(await guest.page.locator('[data-on-this-phone]').count()), 'news on the phone are still offered');
  console.log('9 one setting takes all of it away');

  nothingElseWentWrong([]);
  console.log(`\n${BRAND} on the phone: done.`);
} finally {
  python('from markx.core import settings_store\nfrom markx.core.db import session_scope\nwith session_scope() as db: settings_store.set_setting(db, "phone.enabled", True)');
  await browser.close();
}
