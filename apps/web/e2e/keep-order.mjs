// A buyer without an account keeps the order (D-167), on a 360-pixel phone, in a real browser
// against a running API (8000) and web app (3000) filled by scripts/seed_demo.py (DEMO data). The API
// needs the test-only values of the journeys `telegram-connection` and `email-links` together, and
// so does this one. It plays Telegram (it calls the webhook as Telegram would) and the mail server;
// nothing leaves this machine:
//
//   MARKX_TELEGRAM_…=… MARKX_EMAIL_…=… node e2e/keep-order.mjs [screenshot-folder]
//
// 1. After the order the page says "Keep your order": in my Telegram, by email, send it to myself,
//    and the link itself.
// 2. In Telegram: "Start" keeps it, asks for nothing, and the page says so. The shop accepts, and that
//    comes there. One press stops it.
// 3. By email: a wrong address is corrected. The link comes, and opens the order in another
//    browser. The news come there, with nothing about the place.
// 4. "No more emails" and "This is not mine" each end it with one press on the page, and never by
//    opening it; the first can be taken back.
// 5. The guest closes everything. "I lost my order" on the sign-in page: the bot shows the order, and
//    the address gets the link again. For an address without an order the page says the same.
//
// English and Amharic, axe, 320 pixels, letters twice as large. Names and addresses are made up.
import { spawnSync } from 'node:child_process';
import { randomBytes, randomInt } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

import { playMailServer } from './mail.mjs';
import { accessible, BASE, caller, expect, findOffers, fits, letters, main, nothingElseWentWrong, PHONE, same, SHOPS, signIn, watch } from './phone.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const API = process.env.MARKX_API_ORIGIN || 'http://127.0.0.1:8000';
const SECRET = process.env.MARKX_TELEGRAM_WEBHOOK_SECRET;
expect(SECRET, 'set MARKX_TELEGRAM_WEBHOOK_SECRET to the test-only value the API was started with');
const shots = process.argv[2];
const RUN = `${randomInt(1e7, 1e8)}`;
const DESKTOP = { width: 1280, height: 900 };
const LANGS = ['am', 'en'];
const LANDMARK = 'Behind the demo mall, the green gate';
const words = Object.fromEntries(LANGS.map((lang) => [lang, JSON.parse(readFileSync(new URL(`../messages/${lang}.json`, import.meta.url), 'utf8'))]));
const button = (part, name) => part.getByRole('button', { name, exact: true });

const TELEGRAM = 810_000_000 + randomInt(1e7);
let updateId = randomInt(1_000_000_000);
async function bot(update) {
  const answer = await fetch(`${API}/api/v1/telegram/webhook`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Telegram-Bot-Api-Secret-Token': SECRET }, body: JSON.stringify({ update_id: ++updateId, ...update }) });
  expect(answer.status === 200, `the webhook answered ${answer.status}`);
  return answer.json();
}
const from = { id: TELEGRAM, is_bot: false, first_name: 'Journey', language_code: 'en' };
const chat = { id: TELEGRAM, type: 'private' };
const says = (text) => bot({ message: { message_id: 1, date: Math.floor(Date.now() / 1000), from, chat, text } });
const presses = (data) => bot({ callback_query: { id: '1', from, data, message: { message_id: 2, chat } } });
const buttons = (answer) => (answer.reply_markup?.inline_keyboard ?? []).flat();

/** What MarkX has sent to this Telegram account. */
function sentThere() {
  const done = spawnSync('uv', ['run', 'python', '-c', `import json, sys
from markx.notifications.push import read_dev_push_outbox
print(json.dumps([m["template"] for m in read_dev_push_outbox() if m["telegram_id"] == int(sys.argv[1])]))`, `${TELEGRAM}`], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(done.status === 0, done.stderr.slice(-400));
  return JSON.parse(done.stdout.trim().split('\n').at(-1));
}

const mail = await playMailServer();
const news = () => [...mail.deliver(), ...mail.deliver()];
const browser = await chromium.launch();
try {
  const open = async (who, more = {}) => {
    const page = await (await browser.newContext({ ...PHONE, ...(shots ? { deviceScaleFactor: 2 } : {}), ...more })).newPage();
    watch(page, who);
    return page;
  };
  const done = async (answer, what) => {
    const { status, body } = await answer;
    expect(status >= 200 && status < 300, `${what}: ${status} ${JSON.stringify(body)}`);
    return body;
  };
  const both = async (page, name, lang, ready = null) => {
    if (!shots) return;
    for (const [device, size] of [['desktop', DESKTOP], ['phone', PHONE.viewport]]) {
      await page.setViewportSize(size);
      if (ready) await ready.scrollIntoViewIfNeeded();
      await page.waitForTimeout(300);
      await page.screenshot({ path: `${shots}/keep-order-${name}-${device}-${lang}.png` });
    }
    await page.setViewportSize(PHONE.viewport);
  };
  const checked = async (page, label) => {
    await accessible(page, label);
    await page.setViewportSize({ width: 320, height: 640 });
    await fits(page, `${label}, 320 pixels`);
    await page.setViewportSize(PHONE.viewport);
    await letters(page, 2);
    await fits(page, `${label}, letters twice as large`);
    await letters(page, 1);
  };
  const region = (page) => main(page).locator('[data-keep-order]');

  // 0. An order of a guest. The page after it is shown again for a while, also when it is loaded anew.
  const guest = await open('the guest');
  await guest.addInitScript(() => {
    navigator.share = async (what) => {
      window.shared = what;
    };
  });
  await guest.goto(`${BASE}/en`);
  const asks = caller(guest);
  const { store, offers } = await findOffers(asks, (own) => own.slice(0, 1));
  const area = (await done(asks('GET', '/api/v1/delivery/zones'), 'the areas')).find((zone) => zone.areas.length).areas[0];
  await done(asks('PUT', `/api/v1/cart/items/${offers[0].id}`, { quantity: 1 }), 'the cart');
  const details = { recipient_name: `Demo Guest ${RUN}`, phone: `0911${RUN.slice(0, 6)}`, delivery_area_id: area.id, landmark: LANDMARK, driver_notes: null };
  const deliveries = [{ store_slug: store, method: 'seller_rider' }];
  const quote = await done(asks('POST', '/api/v1/checkout/guest/quote?lang=en', { guest: details, deliveries }), 'the quote');
  const key = `journey-keep-order-${randomBytes(9).toString('hex')}`;
  const order = await done(asks('POST', '/api/v1/checkout/guest?lang=en', { guest: details, deliveries, payment_method: 'cash', expected_total_santim: quote.grand_total_santim, idempotency_key: key }), 'the order');
  const code = order.order_code;
  await guest.evaluate((one) => sessionStorage.setItem('markx-guest-order', one), key);

  // 1. The page after the order.
  for (const lang of LANGS) {
    const k = words[lang].keep;
    await guest.goto(`${BASE}/${lang}/checkout/guest`, { waitUntil: 'networkidle' });
    await region(guest).getByRole('heading', { name: k.title }).waitFor();
    await region(guest).getByRole('link', { name: k.telegram }).waitFor();
    await button(region(guest), k.email).waitFor();
    await button(region(guest), k.share).waitFor();
    await button(main(guest), words[lang].guest.copyLink).waitFor();
    await checked(guest, `after the order (${lang})`);
    await both(guest, 'after', lang, region(guest));
  }
  const k = words.en.keep;
  await guest.goto(`${BASE}/en/checkout/guest`, { waitUntil: 'networkidle' });
  const link = (await main(guest).locator('[data-guest-link]').innerText()).trim();
  await button(region(guest), k.share).tap();
  const shared = await guest.evaluate(() => window.shared);
  expect(shared?.url === link && shared.title.includes(code), `shared: ${JSON.stringify(shared)}`);
  console.log('1 after the order there are three ways to keep it, and the link itself');

  // 2. In Telegram.
  const start = new URL(await region(guest).getByRole('link', { name: k.telegram }).getAttribute('href'));
  expect(start.host === 't.me' && /^ko-[A-Za-z0-9_-]{48}$/.test(start.searchParams.get('start')), `the way to the bot: ${start}`);
  const kept = await says(`/start ${start.searchParams.get('start')}`);
  expect(kept.text.includes(code) && !kept.reply_markup.keyboard, `the bot: ${JSON.stringify(kept)}`);
  const [opens, stops, all] = buttons(kept);
  expect(opens.url.startsWith(`${BASE}/en/track/`) && all.callback_data === 'kept', `its buttons: ${JSON.stringify(buttons(kept))}`);
  await guest.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  await region(guest).getByText(k.inTelegram).waitFor();
  const shop = await open('the shop');
  await shop.goto(`${BASE}/en/sign-in?next=/en/cart`);
  await signIn(shop, SHOPS[store]);
  await shop.waitForURL(`${BASE}/en/cart`);
  const asShop = caller(shop);
  const sellerId = (await asShop('GET', '/api/v1/me')).body.sellers.find((one) => one.store_slug === store).seller_id;
  const orderId = new URL(link).pathname.split('/').at(-1);
  const part = (await done(asks('GET', `/api/v1/track/${orderId}${new URL(link).search}`), 'the order')).seller_orders[0].id;
  const step = (name, body = {}) => done(asShop('POST', `/api/v1/seller/${sellerId}/orders/${part}/${name}`, body), name);
  await step('confirm');
  news();
  expect(same(sentThere(), ['order.seller_confirmed']), `in Telegram: ${sentThere()}`);
  const stopped = await presses(stops.callback_data);
  expect(buttons(stopped).some((one) => one.url === opens.url), 'the link is gone after "nothing more"');
  console.log('2 "Start" keeps it in Telegram and asks for nothing; the news come there until one press stops them');

  // 3. By email, first to a wrong address.
  const wrong = `wrong.${RUN}@example.com`, right = `guest.${RUN}@example.com`;
  const types = async (address) => {
    await region(guest).locator('input[name=email]').fill(address);
    await button(region(guest), k.send).tap();
  };
  await button(region(guest), k.email).tap();
  await checked(guest, 'typing an address');
  await types(wrong);
  await region(guest).getByText('w•••', { exact: false }).waitFor();
  await button(region(guest), k.correct).tap();
  await region(guest).getByText(k.first).waitFor();
  await types(right);
  await region(guest).getByText('g•••', { exact: false }).waitFor();
  // One more is possible, the last (D-190); wrong-address.mjs goes there.
  await button(region(guest), k.correct).tap();
  await region(guest).getByText(k.last).waitFor();
  await button(region(guest), k.correct).tap();
  const first = news();
  expect(same(first.map((one) => [one.to, one.subject]), [[right, `MarkX: Your order ${code}: keep this email`]]), `the first email: ${JSON.stringify(first.map((one) => [one.to, one.subject]))}`);
  await step('ready');
  await step('dispatch');
  const [second] = news();
  expect(second?.subject === `MarkX: Order ${code} is on the way`, `the news: ${second?.subject}`);
  const mailbox = await open('the mailbox');
  const links = (one) => Object.fromEntries([...one.html.matchAll(/<a href="([^"]+)"[^>]*>([^<]*)</g)].map(([, to, label]) => [label, to.replaceAll('&amp;', '&')]));
  for (const one of [...first, second]) {
    for (const never of [RUN.slice(0, 6), 'Demo Guest', 'green gate']) expect(![one.subject, one.text.replaceAll(right, ''), one.html.replaceAll(right, '')].some((text) => text.includes(never)), `an email says “${never}”`);
    await mailbox.setContent(one.html);
    await checked(mailbox, `an email: ${one.subject}`);
  }
  const elsewhere = await open('another browser');
  await elsewhere.goto(links(second)['Open the order'], { waitUntil: 'networkidle' });
  await main(elsewhere).getByRole('heading', { level: 1, name: new RegExp(code) }).waitFor();
  for (const lang of LANGS) {
    await elsewhere.goto(links(second)['Open the order'].replace('/en/', `/${lang}/`), { waitUntil: 'networkidle' });
    await region(elsewhere).getByRole('heading', { name: words[lang].keep.title }).waitFor();
    await checked(elsewhere, `the order's own page (${lang})`);
    await both(elsewhere, 'own-page', lang);
  }
  console.log('3 a wrong address is corrected; the link and the news come by email, and say nothing about the place');

  // 4. One press ends it.
  const reader = await open('who reads the email');
  const ends = async (address, press, words_, name, lang) => {
    await reader.goto('about:blank');
    await reader.goto(address);
    await button(main(reader), press).waitFor();
    // Mail programs open links on their own: only the press does it.
    expect(await main(reader).locator('[data-order-emails=asks]').count() === 1 && await main(reader).getByText(words_).count() === 0, 'opening the page did it already');
    await checked(reader, `${name}, before the press (${lang})`);
    await both(reader, `${name}-asks`, lang);
    await button(main(reader), press).tap();
    await main(reader).getByText(words_).waitFor();
    expect(!reader.url().includes('#'), 'what opens the page stays in the address');
  };
  const stop = links(second)[`No more emails about order ${code}`], notMine = links(second)[`This is not mine: I did not order ${code}`];
  for (const lang of LANGS) {
    const w = words[lang].orderEmails;
    await ends(stop.replace('/en/', `/${lang}/`), w.stop, w.ended, 'no-more', lang);
    await checked(reader, `no more emails (${lang})`);
    await both(reader, 'no-more', lang);
    await button(main(reader), w.undo).tap();
    await main(reader).getByText(w.again).waitFor();
  }
  await reader.goto(`${BASE}/en/order-emails`);
  await main(reader).getByText(words.en.orderEmails.none).waitFor();
  console.log('4 one press on the page from an email ends them, and can be taken back');

  // 5. Everything is closed. Found again.
  await guest.context().close();
  const lost = await open('the guest, later');
  for (const lang of LANGS) {
    const l = words[lang].lostOrder;
    await lost.goto(`${BASE}/${lang}/sign-in`, { waitUntil: 'networkidle' });
    await both(lost, 'sign-in', lang, main(lost).getByRole('link', { name: l.link }));
    await main(lost).getByRole('link', { name: l.link }).tap();
    await lost.waitForURL(`${BASE}/${lang}/lost-order`);
    await main(lost).getByRole('heading', { level: 1, name: l.title }).waitFor();
    await checked(lost, `I lost my order (${lang})`);
    await both(lost, 'lost', lang);
  }
  for (const lang of LANGS) {
    await lost.goto(`${BASE}/${lang}/help#help-lost-order`, { waitUntil: 'networkidle' });
    const answer = main(lost).locator('#help-lost-order');
    await answer.getByText(words[lang].help.lostOrderText).waitFor();
    expect((await answer.getByRole('link').getAttribute('href')) === `/${lang}/lost-order`, 'Help does not lead to the lost order');
    await checked(lost, `Help: I lost my order (${lang})`);
    await both(lost, 'help', lang, answer);
  }
  const l = words.en.lostOrder;
  await main(lost).locator('#help-lost-order').getByRole('link').tap();
  await lost.waitForURL(`${BASE}/en/lost-order`);
  await main(lost).getByRole('link', { name: l.telegramOpen }).waitFor();
  const shown = await says('/start kept');
  expect(same(buttons(shown).map((one) => one.text), [`Open order ${code}`]), `kept in this Telegram: ${JSON.stringify(buttons(shown))}`);
  const answers = [];
  for (const address of [right, `nobody.${RUN}@example.com`]) {
    await lost.goto(`${BASE}/en/lost-order`, { waitUntil: 'networkidle' });
    await main(lost).locator('input[name=email]').fill(address);
    await button(main(lost), l.send).tap();
    answers.push(await main(lost).locator('[data-lost-sent]').innerText());
  }
  expect(answers[0] === answers[1], 'the page says whether there is such an order');
  const again = news();
  expect(same(again.map((one) => [one.to, one.subject]), [[right, 'MarkX: Your open orders']]), `found again: ${JSON.stringify(again.map((one) => [one.to, one.subject]))}`);
  await lost.goto(links(again[0])[`Open order ${code}`], { waitUntil: 'networkidle' });
  await main(lost).getByRole('heading', { level: 1, name: new RegExp(code) }).waitFor();
  for (const lang of LANGS) {
    await ends(notMine.replace('/en/', `/${lang}/`), words[lang].orderEmails.notMineButton, words[lang].orderEmails.notMine, 'not-mine', lang);
    expect(await main(reader).getByRole('button').count() === 0, '"This is not mine" can be taken back');
    await checked(reader, `this is not mine (${lang})`);
    await both(reader, 'not-mine', lang);
  }
  await step('delivery-failed', { reason: 'Demo: nobody opened.' });
  expect(news().length === 0, 'an email goes to somebody who said "This is not mine"');
  await step('return', { reason: 'Demo: back in the shop.' });
  nothingElseWentWrong([]);
  console.log('5 whoever closed the page finds the order again, in Telegram and by email');
  console.log('a guest keeps the order: PASSED');
} finally {
  mail.stop();
  await browser.close();
}
